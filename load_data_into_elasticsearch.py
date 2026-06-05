from elasticsearch import Elasticsearch, helpers
from elasticsearch.helpers import BulkIndexError
from datetime import datetime, timedelta
import json
import os
import time
 
# --- Config ---

ES_HOST = "http://localhost:9200"
ES_INDEX = "cea_curie_jobs"
DATA_FILE_PATH = "cea_logs/curie_jobs.jsonl"
 
# --- Mapping ---

INDEX_MAPPING = {
    "mappings": {
        "properties": {
            "job_id": {"type": "long"},
            "submit_time": {"type": "date", "format": "strict_date_optional_time||epoch_second||epoch_millis"},
            "wait_time": {"type": "long"},
            "run_time": {"type": "long"},
            "allocated_processors": {"type": "integer"},
            "avg_cpu_time_used": {"type": "long"},
            "used_memory_kb": {"type": "long"},
            "requested_processors": {"type": "integer"},
            "requested_time": {"type": "long"},
            "requested_memory": {"type": "long"},
            "status": {"type": "integer"},
            "user_id": {"type": "integer"},
            "group_id": {"type": "integer"},
            "executable_id": {"type": "integer"},
            "queue_id": {"type": "integer"},
            "partition_id": {"type": "integer"},
            "preceding_job_id": {"type": "integer"},
            "think_time": {"type": "long"}
        }
    }
}
 
def create_es_client():
    print(f"Connecting to Elasticsearch at {ES_HOST}...")
    try:
        client = Elasticsearch(
            hosts=[ES_HOST],
            request_timeout=300,
            max_retries=5,
            retry_on_timeout=True
        )

        # client = Elasticsearch(ES_HOST)

        if not client.ping():
            raise ConnectionError("Could not connect to Elasticsearch. Is it running?")

        print("✅ Connection successful!")
        return client

    except Exception as e:
        print(f"❌ Elasticsearch connection error: {e}")
        return None


# def create_es_client():
#     print(f"Connecting to Elasticsearch at {ES_HOST}...")
#     try:
#         client = Elasticsearch(
#             ES_HOST,
#             verify_certs=False,
#             request_timeout=300
#         )

#         info = client.info()
#         print("✅ Connection successful!")
#         print(f"Connected to Elasticsearch {info['version']['number']}")
#         return client

#     except Exception as e:
#         print(f"❌ Elasticsearch connection error: {e}")
#         return None

        
 
def generate_actions(filepath, index_name):
    with open(filepath, 'r', encoding='utf-8') as f:
        for line in f:
            try:
                doc = json.loads(line)

                # Convert 'submit_time' (Unix timestamp) to ISO 8601 string
                if "submit_time" in doc:
                    try:
                        #doc["submit_time"] = datetime.utcfromtimestamp(doc["submit_time"]).isoformat() + "Z"
                        origin = datetime(2024, 1, 1)
                        datetime_obj = origin + timedelta(seconds=doc["submit_time"])
                        doc["submit_time"] = datetime_obj
                    except Exception as e:
                        print(f"⚠️ Failed to parse submit_time: {doc.get('submit_time')} — {e}")
                        doc["submit_time"] = None
                yield {
                    "_index": index_name,
                    "_id": doc["job_id"],
                    "_source": doc
                }

            except json.JSONDecodeError as e:
                print(f"⚠️ Skipping malformed line: {e}")
                continue
 
def ingest_data(client: Elasticsearch):
    if client.indices.exists(index=ES_INDEX):
        print(f"⚠️ Index '{ES_INDEX}' already exists. Deleting for fresh ingestion...")
        client.indices.delete(index=ES_INDEX, ignore=[400, 404])
 
    print(f"📦 Creating index '{ES_INDEX}'...")
    client.indices.create(index=ES_INDEX, body=INDEX_MAPPING, ignore=400)
    print(f"📤 Ingesting jobs from {DATA_FILE_PATH}...")
    try:
        actions = generate_actions(DATA_FILE_PATH, ES_INDEX)
        success, failed = helpers.bulk(client, actions, chunk_size=500, request_timeout=300, raise_on_error=False)
        print(f"✅ Ingestion complete. {success} documents indexed.")
 
        if failed:
            print(f"❌ {len(failed)} document(s) failed to index.")
            for item in failed[:5]:  # show first 5 errors
                print(json.dumps(item, indent=2))
 
    except BulkIndexError as e:
        print(f"❌ Bulk ingestion exception: {len(e.errors)} errors")
        for error in e.errors[:5]:
            print(json.dumps(error, indent=2))
 
    except FileNotFoundError:
        print(f"❌ File not found: {DATA_FILE_PATH}")
 
    except Exception as e:
        print(f"❌ Unexpected ingestion error: {e}")
 
    # Wait a moment before counting

    client.indices.refresh(index=ES_INDEX)
    time.sleep(5)

    try:
        count = client.count(index=ES_INDEX)['count']
        print(f"📊 Final document count in index: {count}")

    except Exception as e:
        print(f"❌ Failed to count documents: {e}")
 
if __name__ == "__main__":
    es_client = create_es_client()
    if es_client:
        ingest_data(es_client)

 