import streamlit as st
import requests
import pandas as pd
import qdrant_client
from qdrant_client import models
from qdrant_client.models import Distance, VectorParams, Filter, FieldCondition, MatchValue, MatchAny, Range
import os
from openai import OpenAI
import time
from PIL import Image
import io

# Configuration
JINA_API_KEY = "jina_5fe832c34e09494196c7764311ae0217yB2g2RXVw8B_cep0PLTPNkGCeyaP"
MODEL = "jina-embeddings-v3"
DIMENSIONS = 1024
QDRANT_URL = "https://22759b96-17a5-4178-a282-980ee712b31d.us-west-2-0.aws.cloud.qdrant.io:6333"
QDRANT_API_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhY2Nlc3MiOiJtIn0.pdLHBp8-SNdeGB6lD2pjYkju7qOa8Zrj5YjeB0aOqYk"
COLLECTION_NAME = "laptop_search"

# Set HuggingFace token for Mistral
os.environ['HF_TOKEN'] = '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'


# Initialize clients
@st.cache_resource
def init_clients():
    qdrant_client_instance = qdrant_client.QdrantClient(
        url=QDRANT_URL,
        api_key=QDRANT_API_KEY,
    )
    
    openai_client = OpenAI(
        base_url="https://router.huggingface.co/v1",
        api_key=os.environ["HF_TOKEN"],
    )
    
    return qdrant_client_instance, openai_client

def get_jina_embedding(text, task="retrieval.query"):
    """Get embedding from Jina AI API"""
    url = "https://api.jina.ai/v1/embeddings"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {JINA_API_KEY}",
    }
    
    data = {
        "input": [text],
        "model": MODEL,
        "dimensions": DIMENSIONS,
        "task": task,
        "late_chunking": False,
    }
    
    try:
        response = requests.post(url, headers=headers, json=data)
        response.raise_for_status()
        return response.json()["data"][0]["embedding"]
    except Exception as e:
        st.error(f"Error getting embedding: {str(e)}")
        return None

def jina_rerank(query, documents, top_k=3):
    """Rerank documents using Jina Reranker"""
    url = "https://api.jina.ai/v1/rerank"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {JINA_API_KEY}",
    }
    
    data = {
        "model": "jina-reranker-v2-base-multilingual",
        "query": query,
        "documents": documents,
        "top_n": top_k
    }
    
    try:
        response = requests.post(url, headers=headers, json=data)
        response.raise_for_status()
        return response.json()["results"]
    except Exception as e:
        st.warning(f"Reranking failed, using original order: {str(e)}")
        return [{"index": i, "relevance_score": 1.0, "document": {"text": doc}} for i, doc in enumerate(documents[:top_k])]

def generate_description(laptop_data, query):
    """Generate laptop description using Mistral"""
    _, openai_client = init_clients()
    
    prompt = f"""
    Based on the following laptop specifications and user query, generate a concise, engaging description (2-3 sentences) that highlights the most relevant features for the user's needs.

    User Query: {query}
    
    Laptop Specifications:
    - Title: {laptop_data.get('title', 'N/A')}
    - Brand: {laptop_data.get('Brand', 'N/A')}
    - Series: {laptop_data.get('Serie', 'N/A')}
    - Screen Size: {laptop_data.get('Screen_Size', 'N/A')} inches
    - RAM: {laptop_data.get('RAM', 'N/A')} GB
    - Processor: {laptop_data.get('Processor_Brand', 'N/A')} {laptop_data.get('CPU_Model', 'N/A')}
    - Storage: {laptop_data.get('Hard_Disk_Size', 'N/A')} GB {laptop_data.get('Storage Type', 'N/A')}
    - OS: {laptop_data.get('Operating_System', 'N/A')}
    - Color: {laptop_data.get('Colour', 'N/A')}
    - Special Features: {laptop_data.get('Special_Feature', 'N/A')}
    - Price: ${laptop_data.get('price', 'N/A')}
    
    Generate a compelling description that focuses on the key benefits for the user:
    """
    
    try:
        completion = openai_client.chat.completions.create(
            model="mistralai/Mistral-7B-Instruct-v0.3",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=150,
            temperature=0.7
        )
        return completion.choices[0].message.content.strip()
    except Exception as e:
        return f"High-quality {laptop_data.get('Brand', '')} {laptop_data.get('Serie', '')} laptop with excellent performance and features suitable for your needs."

def create_filter_conditions(brand, series, color, os, cpu_model, storage_type, min_price, max_price, min_ram, max_ram, min_hd, max_hd, min_ss, max_ss):
    """Create Qdrant filter conditions based on user selections - FIXED VERSION"""
    conditions = []
    
    # Brand filter - exact match
    if brand and brand != "All":
        conditions.append(models.FieldCondition(key="Brand", match=models.MatchValue(value=brand)))
    
    # Series filter - exact match  
    if series and series != "All":
        conditions.append(models.FieldCondition(key="Serie", match=models.MatchValue(value=series)))
    
    # Color filter - exact match
    if color and color != "All":
        conditions.append(models.FieldCondition(key="Colour", match=models.MatchValue(value=color)))
    
    # Operating System filter - exact match
    if os and os != "All":
        conditions.append(models.FieldCondition(key="Operating_System", match=models.MatchValue(value=os)))
    
    # CPU Model filter - exact match
    if cpu_model and cpu_model != "All":
        conditions.append(models.FieldCondition(key="CPU_Model", match=models.MatchValue(value=cpu_model)))
    
    # Storage Type filter - exact match
    if storage_type and storage_type != "All":
        conditions.append(models.FieldCondition(key="Storage_Type", match=models.MatchValue(value=storage_type)))
    
    # Price range filter - FIXED
    if min_price is not None and max_price is not None and min_price < max_price:
        conditions.append(models.FieldCondition(
            key="price", 
            range=models.Range(gte=min_price, lte=max_price)
        ))
    
    # RAM range filter - FIXED
    if min_ram is not None and max_ram is not None and min_ram < max_ram:
        conditions.append(models.FieldCondition(
            key="RAM", 
            range=models.Range(gte=min_ram, lte=max_ram)
        ))
    
    # Hard Drive Size range filter - FIXED
    if min_hd is not None and max_hd is not None and min_hd < max_hd:
        conditions.append(models.FieldCondition(
            key="Hard_Disk_Size", 
            range=models.Range(gte=min_hd, lte=max_hd)
        ))
    
    # Screen Size range filter - FIXED
    if min_ss is not None and max_ss is not None and min_ss < max_ss:
        conditions.append(models.FieldCondition(
            key="Screen_Size", 
            range=models.Range(gte=min_ss, lte=max_ss)
        ))
    
    return models.Filter(must=conditions) if conditions else None

def search_laptops(query, filters=None, limit=5):
    """Search laptops in Qdrant with optional filters"""
    client, _ = init_clients()
    
    # Get query embedding
    query_embedding = get_jina_embedding(query)
    if not query_embedding:
        return []
    
    try:
        # Search in Qdrant with or without filters
        search_results = client.query_points(
            collection_name=COLLECTION_NAME,
            query=query_embedding,
            query_filter=filters,
            limit=limit * 2  # Get more results for reranking
        ).points
        
        if not search_results:
            return []
        
        # Prepare documents for reranking
        documents = []
        for point in search_results:
            doc_text = f"{point.payload.get('title', '')} {point.payload.get('Brand', '')} {point.payload.get('Serie', '')} {point.payload.get('description', '')}"
            documents.append(doc_text)
        
        # Rerank results
        reranked = jina_rerank(query, documents, top_k=limit)
        
        # Return reranked results with original data
        final_results = []
        for result in reranked:
            original_index = result["index"]
            if original_index < len(search_results):
                point = search_results[original_index]
                final_results.append({
                    "payload": point.payload,
                    "score": result["relevance_score"],
                    "id": point.id
                })
        
        return final_results
        
    except Exception as e:
        st.error(f"Search error: {str(e)}")
        return []

def main():
    st.set_page_config(
        page_title="🔍 Laptop Search Engine",
        page_icon="💻",
        layout="wide",
        initial_sidebar_state="expanded"
    )
    
    st.title("AI-Powered Laptop Search Engine")
    st.markdown("Find the perfect laptop using advanced AI search and filtering")
    
    df = pd.read_csv("Final_data.csv")
    brand = df["Brand"].unique().tolist()
    serie = df['Serie'].unique().tolist()
    colour = df['Colour'].unique().tolist()
    Os = df['Operating_System'].unique().tolist()
    storage_type = df['Storage_Type'].unique().tolist()
    cpu_model = df['CPU_Model'].unique().tolist()
    ram_type = df['RAM_Type'].unique().tolist()

    # Initialize clients
    client, _ = init_clients()
    
    with st.sidebar:
        st.header("⚙️ Filters")
        # Updated filter options based on your actual data structure
        brands = ['All'] + brand

        series = ["All"] + serie
        colors = ["All"] + colour
        os_options = ["All"] + Os
        cpu_models = ["All"] + cpu_model
        storage_types = ["All"] + storage_type
                        
        # Price Range
        st.subheader("💰 Price Range")
        col1, col2 = st.columns(2)
        with col1:
            min_price = st.number_input("Min Price ($)", min_value=0, value=0, step=50)
        with col2:
            max_price = st.number_input("Max Price ($)", min_value=0, value=5000, step=50)
        
        # Main Filters
        brand = st.selectbox("Brand", brands)
        series = st.selectbox("Series", series)        
        os = st.selectbox("Operating System", os_options)
        cpu_model = st.selectbox("CPU Model", cpu_models)
        storage_type = st.selectbox("Storage Type", storage_types)
        color = st.selectbox("Color", colors)
        
        # RAM Range
        st.subheader("RAM Range (GB)")
        col1, col2 = st.columns(2)
        with col1:
            min_ram = st.number_input("Min RAM", min_value=0, value=4, step=4)
        with col2:
            max_ram = st.number_input("Max RAM", min_value=0, value=64, step=4)
        
        # Hard Disk Range
        st.subheader("Storage Size (GB)")
        col1, col2 = st.columns(2)
        with col1:
            min_hd = st.number_input("Min Storage", min_value=0, value=128, step=128)
        with col2:
            max_hd = st.number_input("Max Storage", min_value=0, value=2048, step=128)
        
        # Screen Size Range
        st.subheader("Screen Size (Inches)")
        col1, col2 = st.columns(2)
        with col1:
            min_ss = st.number_input("Min Screen", min_value=10.0, value=13.0, step=0.1)
        with col2:
            max_ss = st.number_input("Max Screen", min_value=10.0, value=17.0, step=0.1)

        num_results = st.slider("Number of Results", 1, 15, 5)
    
    # Main search interface
    st.subheader("🔍 Search Query")
    query = st.text_input(
        "Enter your laptop search query:",
        placeholder="e.g., gaming laptop with RTX, lightweight laptop for programming, budget laptop for students",
        help="Describe what kind of laptop you're looking for"
    )
    
    col1, col2, col3 = st.columns([1, 1, 3])
    with col1:
        search_button = st.button("🔍 Search", type="primary")
    with col2:
        if st.button("🧹 Clear Filters"):
            st.rerun()
    
    # Show active filters
    with col3:
        active_filters = []
        if brand != "All": active_filters.append(f"Brand: {brand}")
        if series != "All": active_filters.append(f"Series: {series}")
        if os != "All": active_filters.append(f"OS: {os}")
        if min_price > 0 or max_price < 5000: active_filters.append(f"Price: ${min_price}-${max_price}")
        
        if active_filters:
            st.write("🔧 **Active Filters:** " + " | ".join(active_filters))
    
    if search_button and query:
        with st.spinner("🤖 Searching for the best laptops..."):
            # Create filters
            filters = create_filter_conditions(
                brand, series, color, os, cpu_model, storage_type,
                min_price, max_price, min_ram, max_ram, min_hd, max_hd, min_ss, max_ss
            )
            
            # Debug: Show filter info
            if filters:
                st.info(f"🔍 Applying {len(filters.must)} filter(s) to search...")
            
            # Search
            results = search_laptops(query, filters, num_results)
            
            if not results:
                st.warning("❌ No laptops found matching your criteria. Try adjusting your filters or search query.")
                
                # Suggest trying without filters
                if filters:
                    if st.button("🔄 Try searching without filters"):
                        results = search_laptops(query, None, num_results)
                        if results:
                            st.success(f"✅ Found {len(results)} laptop(s) without filters!")
                return
            
            st.success(f"✅ Found {len(results)} laptop(s) matching your search!")
            
            # Display results
            for i, result in enumerate(results):
                payload = result["payload"]
                score = result["score"]
                
                with st.container():
                    st.markdown("---")
                    
                    # Create two main columns: Image | Content
                    col1, col2 = st.columns([1, 3])
                    
                    with col1:
                        # Display laptop image
                        if 'Image_URL' in payload and payload['Image_URL']:
                            try:
                                st.image(payload['Image_URL'], width=200, caption="")
                            except Exception as e:
                                st.image("https://via.placeholder.com/200x150/f0f0f0/999999?text=Laptop", width=200)
                        else:
                            st.image("https://via.placeholder.com/200x150/f0f0f0/999999?text=Laptop", width=200)
                        
                        # Price and relevance score
                        price = payload.get('price', 'N/A')
                        if price != 'N/A':
                            st.markdown(f"### Price: ${price}")
                        else:
                            st.markdown("### 💰 Price N/A")
                        
                        st.markdown(f"Score : {score:.1%}")
                        
                        # Amazon link
                        if payload.get('URL'):
                            st.markdown(f"[View on our Store]({payload['URL']})")
                    
                    with col2:
                        # Title at the top - MORE ORGANIZED
                        title = payload.get('title', 'Laptop')
                        
                        # Extract key info from title for better organization
                        brand = payload.get('Brand', '')
                        serie = payload.get('Serie', '')
                        screen_size = payload.get('Screen_Size', '')
                        ram = payload.get('RAM', '')
                        storage = payload.get('Hard_Disk_Size', '')
                        cpu = payload.get('CPU_Model', '')
                        
                        # Create organized title display
                        if brand and serie and serie != 'Unknown':
                            main_title = f"{brand} {serie}".upper()
                        elif brand and serie and serie == 'Unknown':
                            main_title = f"{brand}".upper()
                        else:
                            main_title = title.split()[0:3]  # First 3 words
                            main_title = " ".join(main_title) if isinstance(main_title, list) else main_title
                        
                        # Display organized title
                        st.markdown(f"### 🖥️ {main_title}")
                        
                        # Display key specs as subtitle
                        key_specs = []
                        if screen_size: key_specs.append(f'{screen_size}"')
                        if cpu: key_specs.append(f"{cpu}")
                        if ram: key_specs.append(f"{ram}GB RAM")
                        if storage: key_specs.append(f"{storage}GB {payload.get('Storage_Type')}")
                        
                        if key_specs:
                            specs_line = " • ".join(key_specs).upper()
                            st.markdown(f"**{specs_line}**")
                        
                        # Full title as smaller text for reference
                        with st.expander("📝 Full Product Title", expanded=False):
                            st.write(title)
                        
                        # Laptop priorities/specifications in the middle
                        st.markdown("#### 📋 Key Specifications")
                        
                        # Create specification columns
                        spec_col1, spec_col2 = st.columns(2)
                        
                        with spec_col1:
                            specs_html = f"""
                            <div style="background-color: #f8f9fa; padding: 15px; border-radius: 8px; margin: 5px 0;">
                                <p><strong>Brand:</strong> {payload.get('Brand', 'N/A')}</p>
                                <p><strong>Screen:</strong> {payload.get('Screen_Size', 'N/A')}"</p>
                                <p><strong>RAM:</strong> {payload.get('RAM', 'N/A')} GB ({payload.get('RAM_Type', 'N/A')})</p>
                                <p><strong>Storage:</strong> {payload.get('Hard_Disk_Size', 'N/A')} GB ({payload.get('Storage_Type', 'N/A')})</p>
                                <p><strong>Color:</strong> {payload.get('Colour', 'N/A')}</p>
                            </div>
                            """
                            st.markdown(specs_html, unsafe_allow_html=True)
                        
                        with spec_col2:
                            processor_info = f"{payload.get('Processor_Brand', '')} {payload.get('CPU_Model', '')}"
                            
                            specs_html2 = f"""
                            <div style="background-color: #fff2cc; padding: 15px; border-radius: 8px; margin: 5px 0;">
                                <p><strong>Processor:</strong> {processor_info.strip()}</p>
                                <p><strong>Series:</strong> {payload.get('Serie', 'N/A').upper()}</p>
                                <p><strong>OS:</strong> {payload.get('Operating_System', 'N/A')}</p>
                                <p><strong>Special:</strong> {payload.get('Special_Feature', 'N/A')}</p>
                            </div>
                            """
                            st.markdown(specs_html2, unsafe_allow_html=True)
                        
                        # AI-generated description at the bottom
                        st.markdown("#### 🤖 AI-Powered Analysis")
                        with st.spinner("Generating personalized analysis..."):
                            description = generate_description(payload, query)
                        
                        with st.expander("AI Analysis", expanded=False):
                            st.markdown(
                            f'<div style="background-color: #e8f4fd; padding: 15px; border-radius: 8px; border-left: 4px solid #1f77b4; margin-top: 10px;"><p style="margin: 0; line-height: 1.6; font-style: italic;">{description}</p></div>', 
                            unsafe_allow_html=True
                        )
                        
    
    # Footer
    st.markdown("---")
    st.markdown(
        """
        <div style="text-align: center; color: #666; padding: 20px;">
            🚀 Powered by Jina AI Embeddings, Qdrant Vector Database, and Mistral AI<br>
            Built using Streamlit by <a href="https://www.linkedin.com/in/ali-guinga-43770820b/">Ali Guinga</a>
        </div>
        """, 
        unsafe_allow_html=True
    )

if __name__ == "__main__":
    main()