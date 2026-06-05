import requests
import gzip
import shutil
import os
 
# URL for the cleaned CEA-CURIE log
URL = "http://www.cs.huji.ac.il/labs/parallel/workload/l_cea_curie/CEA-Curie-2011-2.1-cln.swf.gz"
DOWNLOAD_DIR = "cea_logs"
FILENAME = os.path.basename(URL)
DEST_PATH = os.path.join(DOWNLOAD_DIR, FILENAME)

print(FILENAME)
print(DEST_PATH)
 
def ensure_dir(path):
    os.makedirs(path, exist_ok=True)
 
def download_file(url, dest_path):
    if os.path.exists(dest_path):
        print(f"File Exists: {dest_path}")
        return dest_path
    print(f"Downloading {url}")
    response = requests.get(url, stream=True)
    
    # Check for HTTP error
    if response.status_code != 200:
        raise Exception(f"Failed to download file: {response.status_code}")
   
    with open(dest_path, 'wb') as f:
        for chunk in response.iter_content(chunk_size=10240):
            f.write(chunk)
    return dest_path
 
def extract_gz(gz_path):
    # Remove .gz extension
    out_path = gz_path[:-3]
    if os.path.exists(out_path):
        print(f"Already extracted: {out_path}")
        return
    print(f"Extracting: {gz_path}")
    with gzip.open(gz_path, 'rb') as f_in:
        with open(out_path, 'wb') as f_out:
            shutil.copyfileobj(f_in, f_out)
 


def main():
    ensure_dir(DOWNLOAD_DIR)
    gz_file = download_file(URL, DEST_PATH)
    extract_gz(gz_file)
 
if __name__ == "__main__":
    main()