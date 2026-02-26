# Installation and Execution

---

## Part 1 — Project Setup (Do this once)

### Step 1: Navigate to the Project Folder

```bash
cd path/to/code-analyzer-v2
```

---

### Step 2: Create a Python Virtual Environment

```bash
python3 -m venv env
```

---

### Step 3: Activate the Virtual Environment

```bash
source env/bin/activate
```

You will see `(env)` appear at the start of your terminal prompt — this means the environment is active.

---

### Step 4: Install Project Dependencies

```bash
pip install -r requirements.txt
```

This installs all required packages: `openai`, `networkx`, `typer`, `rich`, `pathspec`, `tree-sitter`, and `tree-sitter-languages`.

> 📸 *[Insert screenshot of full installation output]*

---

## Part 2 — Prepare and Register the LLM Model

The project uses the **Qwen2.5-Coder** model via Ollama. If the model weights are downloaded as a HuggingFace folder (containing `.safetensors`, `config.json`, `tokenizer.json` etc.), follow these steps to convert and register it with Ollama.

### Step 1: Convert Model Weights to GGUF Format

Ollama requires the model in **GGUF format**. Use `llama.cpp` to convert from HuggingFace format:

```bash
# Clone llama.cpp
git clone https://github.com/ggerganov/llama.cpp.git
cd llama.cpp
pip install -r requirements.txt
```

```bash
# Convert the HuggingFace model folder to GGUF
python3 convert_hf_to_gguf.py /path/to/qwen2.5-coder-folder \
  --outfile qwen2.5-coder.gguf \
  --outtype q4_K_M
```

This produces a single `qwen2.5-coder.gguf` file.

---

### Step 2: Update the Modelfile

Open the `Modelfile` in the project root and update the `FROM` line to point to the generated GGUF file:

```
FROM /path/to/llama.cpp/qwen2.5-coder.gguf
PARAMETER temperature 0.2
```

---

### Step 3: Register the Model with Ollama

Navigate back to the project root and register the model:

```bash
cd path/to/code-analyzer-v2
ollama create qwen2.5-coder -f Modelfile
```

Verify the model is registered:

```bash
ollama list
```

You should see `qwen2.5-coder` in the list.

---

## Part 3 — Start the LLM Server

### Option A: Using Ollama (macOS — Recommended)

Open a **second terminal window/tab** and run:

```bash
ollama serve
```

Leave this running. Do not close this terminal.

**Verify it is working** (back in first terminal):

```bash
curl http://localhost:11434/v1/models
```

> 📸 *[Insert screenshot of Ollama server running and curl output]*

---

### Option B: Using vLLM (Linux / NVIDIA GPU)

Open a **second terminal window/tab** and run:

```bash
python3 -m vllm.entrypoints.openai.api_server --model /path/to/qwen2.5-coder-folder
```

**Verify it is working:**

```bash
curl http://localhost:8000/v1/models
```

---

## Part 4 — Run the Analyzer

### Step 5: Run with Ollama

```bash
python3 main.py analyze <path_to_folder> --vllm-url http://localhost:11434/v1
```

### OR Run with vLLM

```bash
python3 main.py analyze <path_to_folder> --vllm-url http://localhost:8000/v1
```

---

### Step 6: Select an Analysis Mode

When the tool starts, an interactive menu appears. Type a number and press **Enter**:

```
1 — Full Analysis (Everything)
2 — Quick Syntax Check & Fix
3 — Semantic Bug Detection (LLM)
4 — Structural Assessment (Call Graph, Dead Code)
5 — Redundancy & Duplicate Check
```

**What happens for each option:**

**Option 1 — Full Analysis**
Runs all phases in sequence: syntax check → structural analysis → semantic bug detection → redundancy check. Produces the most complete report. Best for a full audit of a codebase.

**Option 2 — Quick Syntax Check & Fix**
Scans every file for syntax errors using Python's `ast` parser and `tree-sitter` (for Java/C++). For each error found, the LLM suggests a fix interactively. The user can review and apply the fix manually. Ends by saving `report.json` and `report.html`.

**Option 3 — Semantic Bug Detection (LLM)**
Uses the LLM (Qwen2.5-Coder) to audit each function and class for logic errors, null pointer issues, security vulnerabilities, and bad error handling. Displays bugs by severity (Critical / High / Medium / Low) and shows a suggested corrected version of the code.

**Option 4 — Structural Assessment**
Builds a symbol table and call graph of the codebase. Reports:
- **Unused variables** — variables assigned but never read
- **Uncalled functions** — functions defined but never invoked
- **Recursive / cycle calls** — functions that call each other in a loop
- **Circular imports** — modules that import each other circularly

**Option 5 — Redundancy & Duplicate Check**
Compares all functions across files and flags pairs that are similar or duplicate. Shows the similarity percentage, the reason they are considered duplicates, and suggests which one to keep or merge.

> 📸 *[Insert screenshot of analysis running and results]*

---

### Step 7: View the Generated Reports

After the run completes, two report files are saved automatically:

```bash
open report.html
```

> 📸 *[Insert screenshot of report.html in the browser]*
