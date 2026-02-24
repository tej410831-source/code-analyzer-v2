# Running the Code Analyzer with Local LLMs

This guide explains how to run the Advanced Code Analyzer using local models via **Ollama** or **vLLM**.

---

## 1. Using Ollama (Recommended for macOS / Local Machines)

Ollama is the easiest way to run local models on your machine (especially Mac/Windows).

### Step 1: Install Ollama
If you haven't already, download and install Ollama from [ollama.com](https://ollama.com).

### Step 2: Start the Ollama Server
Open a terminal and start the background server:
```bash
ollama serve
```

### Step 3: Pull and Run the Model
In a new terminal tab, pull the required model (we recommend `qwen2.5-coder` for code analysis tasks):
```bash
ollama pull qwen2.5-coder
```
*(You can also use `ollama run qwen2.5-coder` to test it in the terminal. Type `/bye` to exit).*

### Step 4: Run the Analyzer
Execute the analyzer pointing to the Ollama OpenAI-compatible endpoint. 
Ollama runs on port `11434` by default:
```bash
python3 main.py analyze <path_to_folder> --vllm-url http://localhost:11434/v1
```
*(Note: Because this is the default URL in `main.py`, you can usually just run `python3 main.py analyze <path_to_folder>`)*

---

## 2. Using vLLM (Recommended for Linux / Dedicated GPUs)

vLLM is a high-throughput, memory-efficient inference engine that is ideal if you have a dedicated NVIDIA GPU.

### Step 1: Install vLLM
Activate your Python environment and install vLLM:
```bash
pip install vllm
```

### Step 2: Start the vLLM Server
Start the OpenAI-compatible API server using your chosen HuggingFace model. 
For example, to run the Qwen 2.5 Coder 7B model:
```bash
python3 -m vllm.entrypoints.openai.api_server --model Qwen/Qwen2.5-Coder-7B-Instruct
```
*Note: This will download the model weights from HuggingFace if they aren't already cached.*

### Step 3: Run the Analyzer
Execute the analyzer pointing to the vLLM API endpoint. 
vLLM runs on port `8000` by default:
```bash
python3 main.py analyze <path_to_folder> --vllm-url http://localhost:8000/v1
```

---

## Troubleshooting

- **Connection Refused**: Ensure that either the `ollama serve` or the `vllm` process is actively running in a separate terminal window.
- **Model Name Mismatches**: If your specific setup requires passing a model name to the API, you can modify `llm_client` initialized in `main.py` depending on what you pulled. Currently, the client uses sensible defaults for the OpenAI endpoints.
