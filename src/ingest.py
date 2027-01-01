"""
Ingestion system - loads story bible files into vector database
"""

import argparse
import os
from pathlib import Path
import sys
import time
import faiss
import numpy as np
import pickle
if __package__:
    from .openai_client import get_openai_client
    from .sources import discover, open_candidate
else:
    from openai_client import get_openai_client
    from sources import discover, open_candidate

def create_faiss_index(sections):
    """Create FAISS index from sections with embeddings"""
    print("Creating FAISS index...")

    # Extract embeddingss and convert to numpy array
    embeddings = []
    metadata = []

    for section in sections:
        if 'embedding' in section:
            embeddings.append(section['embedding'])
            metadata.append({
                'header': section['header'],
                'content': section['content'],
                'level': section['level'],
                'file': section.get('file', 'unknown')
            })

    # convert to numpy array
    embedding_array = np.array(embeddings, dtype=np.float32)

    # create FAISS index (cosine similarity)
    dimension = embedding_array.shape[1] 
    index = faiss.IndexFlatIP(dimension)

    # Normailze vectors for cosine similarity
    faiss.normalize_L2(embedding_array)

    # add vectors to index
    index.add(embedding_array)

    print(f"FAISS index created with {index.ntotal} vectors")
    return index, metadata

def save_index_and_metadata(index, metadata, base_path="data/"):
    """Save FAISS index and metadata to disk"""
    os.makedirs(base_path, exist_ok=True)

    faiss.write_index(index, f"{base_path}story_bible.index")

    with open(f"{base_path}metadata.pkl", 'wb') as f:
        pickle.dump(metadata, f)

    print(f"Saved index and metadata to {base_path}")

def get_embeddings(text, model="text-embedding-3-small"):
    """Get embeddings for a piece of text"""
    client = get_openai_client()
    try:
        response = client.embeddings.create(
            input=text,
            model=model
        )
        return response.data[0].embedding
    except Exception as e:
        print(f"Error getting embeddings: {e}")
        return None

def get_embeddings_batch(texts, model="text-embedding-3-small"):
     """Get embeddings for multiple texts at once (more efficient)"""
     client = get_openai_client()
     try:
         response = client.embeddings.create(
             input=texts,
             model=model
         )
         return [item.embedding for item in response.data]
     except Exception as e:
         print(f"Error getting batch embeddings: {e}")
         return None



def parse_all_bible_files(root="bible_content"):
    """Parse discovered candidates; these are not approved canon."""
    all_sections = []
    files = discover(root).paths

    print(f"Found {len(files)} files to process")

    for relative_path in files:
        file_path = str(Path(root) / relative_path)
        # Extract category from folder structure
        category = os.path.dirname(file_path).split('/')[-1]

        with open_candidate(root, relative_path) as source:
            sections = parse_markdown_file(file_path, source=source)

        # Add category metadata to each section
        for section in sections:
            section['category'] = category

        all_sections.extend(sections)
        print(f" {file_path}: {len(sections)} sections")

    return all_sections


def parse_markdown_file(file_path, get_embeds=False, *, source=None):
    # print(f"Parsing {file_path}")

    if source is None:
        with open(file_path, 'r', encoding='utf-8') as file:
            content = file.read()
    else:
        content = source.read()

    sections = []
    lines = content.split('\n')
    current_section = {"header": "", "content": "", "level": 0}

    for line in lines:
        if line.startswith('#'):
            # Save previous section if it has content
            if current_section["content"].strip():
                sections.append(current_section.copy())

            # Start a new section
            level = len(line) - len(line.lstrip('#'))
            header = line.lstrip("# ").strip()
            current_section = {
                "header": header,
                "content": "",
                "level": level,
                "file": file_path
            }
        else:
            current_section["content"] += line + "\n"

    # Append last section if it has content
    if current_section["content"].strip() and current_section["header"].strip():
        sections.append(current_section.copy())

    if get_embeds and sections:
        print(f" Getting embeddings for {len(sections)} sections...")
        texts = [f"{s['header']}\n{s['content']}" for s in sections]
        embeddings = get_embeddings_batch(texts)

        if embeddings:
            for i, embedding in enumerate(embeddings):
                sections[i]['embedding'] = embedding

    time.sleep(0.5)

    return sections

# def main():
#     print("Story Bible Ingestion System")
#     print("Environment Loaded")

#     # Test Nerina file parsing
#     # sections = parse_markdown_file("bible_content/characters/Character_Bible_NERINA_v1.10_LOCKED.md")

#     all_sections = parse_all_bible_files()

#     print(f"\nTotal sections found: {len(all_sections)}")

#     # Show breakdown by category
#     from collections import Counter
#     categories = Counter(section['category'] for section in all_sections)
#     for category, count in categories.items():
#         print(f"  {category}: {count} sections")

#     api_key = os.getenv('OPENAI_API_KEY')
#     if api_key:
#         print("OpenAI API key configured")
#     else:
#         print('OpenAI API key not found in .env file')
def main(argv=None):
    parser = argparse.ArgumentParser(description="Legacy ingestion; not approved canon indexing.")
    parser.add_argument("--root", default="bible_content", help="Private source collection root")
    args = parser.parse_args(argv)
    print("Legacy ingestion: candidates are not approved canon.")
    try:
        result = discover(args.root)
    except (OSError, ValueError) as exc:
        print(f"Source discovery failed: {exc}", file=sys.stderr)
        return 1
    print(f"Found {len(result.paths)} candidate files; exclusions: {result.exclusions}")
    if not result.paths:
        print("No eligible source candidates found.", file=sys.stderr)
        return 1
    
    all_sections = []
    for relative_path in result.paths:
        filepath = str(Path(args.root) / relative_path)
        print(f"Processing: {filepath}")
        with open_candidate(args.root, relative_path) as source:
            sections = parse_markdown_file(filepath, get_embeds=True, source=source)
        all_sections.extend(sections)
        print(f" -> {len(sections)} sections")

    print(f"\nTotal: {len(all_sections)} sections processed")
    # sections = parse_markdown_file(nerina_file, get_embeds=True)
    # print(f"Processed {len(sections)} sections")

    # Create and save FAISS index
    index, metadata = create_faiss_index(all_sections)
    save_index_and_metadata(index, metadata)

    print("FAISS index created and saved successfully!")
    return 0

if __name__ == "__main__":
    sys.exit(main())
