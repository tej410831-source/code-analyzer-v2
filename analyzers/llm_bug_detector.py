"""
LLM-Powered Bug Detector
Uses vLLM (Qwen2.5-Coder) for semantic bug detection.
"""

from pathlib import Path
from typing import List, Dict
import json
from utils.llm_utils import extract_json, robust_json_load

class SemanticBug:
    """
    Represents a detected semantic or logical bug in the codebase.
    Encapsulates the bug type, severity, location, and a suggested fix.
    """
    def __init__(self, bug_type: str, severity: str, line: int, description: str, suggestion: str):
        self.type = bug_type
        self.severity = severity
        self.line = line
        self.description = description
        self.suggestion = suggestion

class LLMBugDetector:
    """
    Detects semantic bugs using LLM inference by analyzing isolated functions 
    or full files. Formulates rich context prompts including class context, 
    dependencies, and globals to reduce LLM hallucinations and improve accuracy.
    """
    
    def __init__(self, llm_client):
        self.llm_client = llm_client
    
    async def analyze_symbol(
        self, 
        symbol_name: str, 
        code: str, 
        language: str, 
        file_path: Path,
        class_context: str = "",
        dependency_hints: str = "",
        global_vars: str = "",
        imports_list: str = "",
        verbose: bool = False
    ) -> tuple[List[SemanticBug], str]:
        """
        Analyzes a specific symbol (such as a function or method) by sending a 
        targeted prompt to the LLM. The prompt is enriched with the symbol's 
        surrounding class context, upstream dependencies, and module-level globals 
        to ensure accurate, context-aware bug detection.
        
        Args:
            symbol_name (str): The name of the function or method being analyzed.
            code (str): The raw source code of the symbol.
            language (str): The programming language (e.g., 'python').
            file_path (Path): The path to the file containing the symbol.
            class_context (str): The skeleton of the enclosing class, if applicable.
            dependency_hints (str): Information about functions/classes this symbol calls.
            global_vars (str): Module-level global variables available to the symbol.
            imports_list (str): The list of imports available in the file.
            verbose (bool): If True, prints the complete constructed LLM prompt.
            
        Returns:
            tuple[List[SemanticBug], str]: A tuple containing a list of detected SemanticBug 
                                           objects and the LLM's proposed corrected code block.
        """
        prompt = self._build_focused_prompt(
            symbol_name, code, language, file_path.name, 
            class_context, dependency_hints, global_vars, imports_list
        )
        
        if verbose:
            print(f"\n[bold blue]--- LLM FOCUSED AUDIT PROMPT ({symbol_name} in {file_path.name}) ---[/bold blue]")
            print(prompt)
            print("[bold blue]--------------------------------------------------[/bold blue]\n")
            
        try:
            response = await self.llm_client.generate_completion(prompt, temperature=0.1)
            result = robust_json_load(response)
            
            if not result or not result.get("issues"):
                return [], ""
            
            bugs = []
            for issue in result.get("issues", []):
                bugs.append(SemanticBug(
                    bug_type=issue.get("type", "bug"),
                    severity=issue.get("severity", "medium"),
                    line=issue.get("line", 0),
                    description=issue.get("description", ""),
                    suggestion=issue.get("suggestion", "")
                ))
            
            corrected_code = result.get("corrected_code", "")
            return bugs, corrected_code
        except Exception as e:
            print(f"Focused analysis failed for {symbol_name}: {e}")
            return [], ""

    def _build_focused_prompt(
        self, name: str, code: str, lang: str, file: str, 
        class_ctx: str, dep_hints: str, global_vars: str, imports: str
    ) -> str:
        """
        Constructs the detailed system prompt for the localized `analyze_symbol` workflow.
        Assembles module context, class skeletons, structural dependencies, and the target 
        code block, instructing the LLM to output a strict JSON format containing bugs and fixes.
        
        Args:
            name (str): Target symbol name.
            code (str): Target symbol source code.
            lang (str): Programming language.
            file (str): File name.
            class_ctx (str): Enclosing class context/skeleton.
            dep_hints (str): Textual representation of upstream dependencies.
            global_vars (str): File-level global variables.
            imports (str): File-level imports.
            
        Returns:
            str: The fully formatted LLM prompt string.
        """
        ctx_section = ""
        
        # Module-level context (imports and globals)
        if imports or global_vars:
            ctx_section += "\n**Module Context:**\n"
            if imports:
                ctx_section += f"Imports:\n{imports}\n"
            if global_vars:
                ctx_section += f"Global Variables:\n{global_vars}\n"
        
        # Code Section: Use Class Context if available (it includes the target body), else use raw code
        if class_ctx:
            code_block = f"\n**Class Context (Skeleton):**\n```{lang}\n{class_ctx}\n```\n"
        else:
            code_block = f"\n**Target Code:**\n```{lang}\n{code}\n```\n"
        
        # Call Graph (Dependencies)
        dep_section = ""
        if dep_hints:
            dep_section = f"{dep_hints}\n"

        return f"""You are a professional {lang} code auditor.
Your goal is to find real, logical bugs and provide a concrete code patch for each. 

**CRITICAL: BE EXTREMELY PEDANTIC.** If you see something that looks even slightly incorrect, like an unreachable loop, a potential stack overflow, or a "race condition" (even if unlikely), YOU MUST REPORT IT.

**Target File:** {file}
**Target Symbol:** {name}
{ctx_section}
{code_block}
{dep_section}

**Focus on:**
1. DEFINITE crashes or runtime errors.
2. LOGIC ERRORS that break core functionality (including unreachable code).
3. SECURITY vulnerabilities.
4. DATA CORRUPTION symptoms.
5. RACE CONDITIONS or concurrency issues (even if theoretical).

**Strict Rules:**
1. List ALL detected issues in the "issues" array.
2. Provide a SINGLE "corrected_code" block that fixes ALL listed issues simultaneously.
3. The "corrected_code" MUST be the COMPLETE replacement for the target symbol (function/class).
4. DO NOT provide "code_patch" inside individual issue objects.
5. DO NOT report style, naming, or minor best practice violations.
6. Respond ONLY with the JSON object.

Respond with a JSON object:
{{
  "issues": [
    {{
      "type": "logic_error|security|performance|error_handling|race_condition",
      "severity": "critical|high|medium|low",
      "line": <line_number>,
      "description": "<extremely detailed plain-text description of why it is a bug, be pedantic>",
      "suggestion": "<plain-text description of how to resolve>"
    }}
  ],
  "corrected_code": "<complete fixed code for the entire symbol, resolving ALL issues>"
}}"""

    async def analyze_audit_unit(
        self,
        symbol_name: str,
        layer1: str,
        layer2: str,
        layer3: str,
        layer4: str,
        language: str,
        file_name: str,
        verbose: bool = False
    ) -> tuple[List[SemanticBug], str, str, str]:
        """
        Executes an advanced, high-fidelity bug detection pass on an 'Audit Unit' 
        using a multi-layered Context Packet. Demands the LLM to perform a mental 
        execution trace and a 'Socratic Self-Critique' to drastically reduce false positives.
        
        Args:
            symbol_name (str): The target symbol being audited.
            layer1 (str): World state / module globals and imports.
            layer2 (str): Upstream API map (definitions of things the target relies on).
            layer3 (str): The target source code to audit.
            layer4 (str): Dependency contracts (what the target returns/mutates).
            language (str): Programming language.
            file_name (str): The name of the file being processed.
            verbose (bool): If True, prints the generated High-Fidelity prompt.
            
        Returns:
            tuple[..., str, str, str]: A tuple of:
                - List[SemanticBug]: Detected and critiqued bugs.
                - str: The corrected target code.
                - str: The LLM's internal execution mock trace (Step 1).
                - str: The LLM's Socratic critique of its own findings (Step 3).
        """
        prompt = self._build_audit_unit_prompt(symbol_name, layer1, layer2, layer3, layer4, language, file_name)

        if verbose:
            print(f"\n[bold blue]--- HIGH-FIDELITY AUDIT PROMPT ({symbol_name}) ---[/bold blue]")
            print(prompt)
            print("[bold blue]--------------------------------------------------[/bold blue]\n")

        try:
            response = await self.llm_client.generate_completion(prompt, temperature=0.1)
            result = robust_json_load(response)

            if not result:
                return [], "", "", ""

            bugs = []
            for issue in result.get("issues", []):
                bugs.append(SemanticBug(
                    bug_type=issue.get("type", "bug"),
                    severity=issue.get("severity", "medium"),
                    line=issue.get("line", 0),
                    description=issue.get("description", ""),
                    suggestion=issue.get("suggestion", "")
                ))

            corrected_code = result.get("corrected_code", "")
            mock_trace = result.get("mock_trace", "")
            socratic_critique = result.get("socratic_critique", "")
            
            return bugs, corrected_code, mock_trace, socratic_critique
        except Exception as e:
            print(f"High-fidelity analysis failed for {symbol_name}: {e}")
            return [], "", "", ""

    def _build_audit_unit_prompt(
        self, name: str, layer1: str, layer2: str, layer3: str, layer4: str, lang: str, file_name: str
    ) -> str:
        """
        Constructs the High-Fidelity Multi-Layered prompt for `analyze_audit_unit`.
        Separates the context into rigid XML-like blocks (<LAYER_1...>, etc.) and defines 
        a strict three-step reasoning process (Trace, Find, Critique) for the LLM.
        """
        return f"""You are a Senior Semantic Code Auditor for {lang}.
Your job is to find state mismatches, contract violations, logic contradictions, and memory leaks.
You must perform a 'mental-model' trace and a 'Socratic Self-Critique' before finalizing issues.

<LAYER_1_THE_WORLD>
Follow this code to understand the global state BEFORE the target runs:
```{lang}
{layer1}
```
</LAYER_1_THE_WORLD>

<LAYER_2_THE_UPSTREAM_API_MAP>
These functions/classes exist upstream. Assume they behave EXACTLY as their contracts describe:
```{lang}
{layer2}
```
</LAYER_2_THE_UPSTREAM_API_MAP>

<LAYER_3_THE_TARGET>
This is the ONLY code you are tasked to audit for bugs during this pass. Look for mismatches with the other layers.
```{lang}
{layer3}
```
</LAYER_3_THE_TARGET>

<LAYER_4_THE_DEPENDENCY_CONTRACTS>
The target calls these external or internal dependencies. Note their ownership and contracts:
```{lang}
{layer4}
```
</LAYER_4_THE_DEPENDENCY_CONTRACTS>

**Your Task (The Three-Step Prompt):**
Step 1: Trace the data flow through the global code (Layer 1) into the target (Layer 3). Output this as 'mock_trace'.
Step 2: Find semantic bugs based on that trace (e.g., Unchecked Contracts, Logic Contradictions, Resource Leaks, Type Mismatches). CRITICAL: explicitly verify DATA TYPES when combining variables or invoking functions. If the Upstream API Map indicates a function returns a string, and Layer 3 adds an integer to it, that is a logic error!
Step 3: Critique your findings ('socratic_critique'). Ask yourself: "Is there a logical reason this code was written this way? Am I misinterpreting the Global Context?" Filter out style warnings.

Respond ONLY with a JSON object in this format:
{{
  "mock_trace": "<Step 1: brief mental-execution trace detailing state changes before the target runs>",
  "socratic_critique": "<Step 3: defense pass questioning your own findings to filter out false positives>",
  "issues": [
    {{
      "type": "logic_error|security|performance|error_handling|race_condition",
      "severity": "critical|high|medium|low",
      "line": <line_number_inside_target>,
      "description": "<plain-text description of the semantic failure>",
      "suggestion": "<plain-text suggestion>"
    }}
  ],
  "corrected_code": "<complete fixed code for LAYER 3 ONLY, resolving ALL issues. If no issues, leave empty.>"
}}"""

    async def analyze_code(self, file_path: Path, code: str, language: str, verbose: bool = False) -> tuple[List[SemanticBug], str]:
        """
        Analyzes an entire source file iteratively in a single LLM pass.
        Useful for smaller scripts where isolating individual symbols is unnecessary.
        
        Args:
            file_path (Path): Path to the target file.
            code (str): The complete source code of the file.
            language (str): Programming language.
            verbose (bool): If True, prints the generated whole-file prompt.
            
        Returns:
            tuple[List[SemanticBug], str]: Detected bugs and the entire corrected file.
        """
        prompt = self._build_detection_prompt(file_path, code, language)
        
        if verbose:
            print(f"\n[bold blue]--- LLM WHOLE FILE AUDIT PROMPT ({file_path.name}) ---[/bold blue]")
            print(prompt)
            print("[bold blue]--------------------------------------------------[/bold blue]\n")
        
        try:
            response = await self.llm_client.generate_completion(prompt, temperature=0.1)
            # Parse JSON response
            result = robust_json_load(response)
            
            if not result or not result.get("issues"):
                return [], ""
            
            bugs = []
            for issue in result.get("issues", []):
                bugs.append(SemanticBug(
                    bug_type=issue.get("type", "bug"),
                    severity=issue.get("severity", "medium"),
                    line=issue.get("line", 0),
                    description=issue.get("description", ""),
                    suggestion=issue.get("suggestion", "")
                ))
            
            corrected_code = result.get("corrected_code", "")
            return bugs, corrected_code
        except Exception as e:
            print(f"Whole-file analysis failed for {file_path}: {e}")
            return [], ""
    
    def _build_detection_prompt(self, file_path: Path, code: str, language: str) -> str:
        """
        Constructs the system prompt for the whole-file `analyze_code` workflow.
        Instructs the LLM to locate logical and security bugs across the absolute scope
        of the provided script and return a holistic JSON response.
        """
        return f"""You are a senior {language} code auditor. 
Identify ONLY concrete, actionable logical bugs and provide a code patch for each.
BE EXTREMELY PEDANTIC. Report anything that breaks logic or creates risks.

**Focus on:**
1. Potential crashes or runtime errors.
2. Serious logic flaws (including unreachable code blocks).
3. Security vulnerabilities.
4. Concurrency or race conditions.

**Rules:**
1. Provide a "corrected_code" field that contains the COMPLETE file content with all fixes applied.
2. List ALL detected issues in the "issues" array.
3. No style/formatting issues.

File: {file_path.name}
```{language}
{code}
```

Respond with a JSON object:
{{
  "issues": [
    {{
      "type": "logic_error|security|performance|error_handling|race_condition",
      "severity": "critical|high|medium|low",
      "line": <line_number>,
      "description": "<plain-text description>",
      "suggestion": "<plain-text resolution steps>"
    }}
  ],
  "corrected_code": "<complete fixed code for the entire file>"
}}"""
