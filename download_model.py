import os
from huggingface_hub import hf_hub_download

repo_id = "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF"
filename = "qwen2.5-coder-3b-instruct-q4_k_m.gguf"
local_dir = "models"

print(f"Downloading {filename} from {repo_id} to {local_dir}...")
hf_hub_download(
    repo_id=repo_id,
    filename=filename,
    local_dir=local_dir,
    local_dir_use_symlinks=False
)
print("Download complete.")
