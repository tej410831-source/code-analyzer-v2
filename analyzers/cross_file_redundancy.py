import ast
import re
import json
import difflib
from typing import List, Dict
from pathlib import Path
from core.symbol_table import Symbol, SymbolType


class DuplicateFunction:
    """
    Data class representing a detected pair of functionally duplicate functions.
    Stores the competing symbols, their structural similarity score, and LLM reasoning.
    """
    def __init__(self, functions: List[Symbol], similarity: float, reason: str):
        self.functions = functions
        self.similarity = similarity
        self.reason = reason
        self.suggestion = ""


class CrossFileRedundancyDetector:
    """
    Detects semantic duplicates: functions with same LOGIC but different NAMES/VARIABLES.
    
    Pipeline:
      1. Structural Filter  — compare AST fingerprints to find candidate pairs
      2. LLM Verification   — ask the model to confirm functional equivalence
    """

    # Dunder methods to skip — boilerplate that is naturally similar across classes
    SKIP_METHODS = {
        '__init__', '__str__', '__repr__', '__eq__', '__ne__', '__lt__', '__gt__',
        '__le__', '__ge__', '__hash__', '__len__', '__bool__', '__del__',
        '__enter__', '__exit__', '__iter__', '__next__', '__getitem__', '__setitem__',
        '__contains__', '__call__', '__new__', '__setattr__', '__getattr__',
    }

    MIN_BODY_LINES = 3           # minimum function body lines to consider
    AST_SIMILARITY_THRESHOLD = 0.30  # structural similarity cutoff for LLM pass
    AUTO_CONFIRM_THRESHOLD = 0.95    # above this → auto-confirm without LLM (near-exact structure only)

    def __init__(self, symbol_table, llm_client=None):
        """
        Initializes the redundancy detector.
        
        Args:
            symbol_table (SymbolTableBuilder): The populated project symbol table.
            llm_client: The LLM client used for semantic verification of structural matches.
        """
        self.symbol_table = symbol_table
        self.llm_client = llm_client

    # ── Main entry point ─────────────────────────────────────────────
    async def detect_duplicates(self, console=None) -> List[DuplicateFunction]:
        """
        Executes the full deduplication pipeline across the codebase:
        1. Finds exact text-match duplicates within the same scope.
        2. Filters functions (skipping dunders and tiny methods).
        3. Generates AST-based structural fingerprints for all candidates.
        4. Compares fingerprints pairwise; discards low-similarity pairs.
        5. Auto-confirms near-identical matches (>= 95% similarity).
        6. Dispatches ambiguous structural matches (>= 30%) to the LLM for deep 
           semantic verification.
           
        Args:
            console: Rich console object for progress output (optional).
            
        Returns:
            List[DuplicateFunction]: Detected duplicates with explanations and suggestions.
        """
        duplicates = []

        # ── Step 0: exact duplicate definitions (same name, same scope) ──
        seen_files = {sym.file for sym in self.symbol_table.symbols.values()}

        for file_path in seen_files:
            try:
                source = file_path.read_text(encoding='utf-8')
                tree = ast.parse(source)
                exact_dups = self._find_duplicate_defs(tree, file_path, source)
                if exact_dups:
                    duplicates.extend(exact_dups)
                    if console:
                        for dup in exact_dups:
                            f1, f2 = dup.functions
                            console.print(
                                f"  [red]⚠ Exact duplicate: {f1.name}() at lines "
                                f"{f1.line} & {f2.line} in {file_path.name}[/red]"
                            )
            except Exception:
                pass

        # ── Step 1: collect candidate functions ──────────────────────
        functions = [
            s for s in self.symbol_table.symbols.values()
            if s.type == SymbolType.FUNCTION
            and s.body_code
            and len(s.body_code.strip().splitlines()) >= self.MIN_BODY_LINES
            and s.name not in self.SKIP_METHODS
        ]

        if console:
            console.print(
                f"  [dim]Comparing {len(functions)} functions for similarity "
                f"(skipped dunder methods)...[/dim]"
            )

        # ── Step 2: generate structural fingerprints ─────────────────
        fingerprints: Dict[str, str] = {}
        for func in functions:
            try:
                fp = self._fingerprint(func.body_code, func.file.suffix)
                fingerprints[func.qualified_name] = fp
            except Exception:
                fingerprints[func.qualified_name] = ""

        # ── Step 3: pairwise comparison ──────────────────────────────
        functions.sort(key=lambda x: x.qualified_name)
        compared_pairs = set()  # track already-compared pairs to avoid duplicates

        for i, func1 in enumerate(functions):
            fp1 = fingerprints.get(func1.qualified_name, "")
            if not fp1:
                continue

            for func2 in functions[i + 1:]:
                fp2 = fingerprints.get(func2.qualified_name, "")
                if not fp2:
                    continue

                # ensure each pair is only compared once
                pair_key = tuple(sorted([func1.qualified_name, func2.qualified_name]))
                if pair_key in compared_pairs:
                    continue
                compared_pairs.add(pair_key)

                # skip methods of the same class (e.g. get vs set)
                if (func1.parent_name and func2.parent_name
                        and func1.parent_name == func2.parent_name):
                    continue

                # structural similarity
                sim = difflib.SequenceMatcher(None, fp1, fp2).ratio()

                if console:
                    console.print(
                        f"  [dim]{func1.name} ({func1.file.name}:{func1.line}) vs "
                        f"{func2.name} ({func2.file.name}:{func2.line}): "
                        f"structural={sim:.0%}[/dim]"
                    )

                if sim < self.AST_SIMILARITY_THRESHOLD:
                    continue

                # ── Step 4: LLM verification ─────────────────────────
                scope = "same-file" if func1.file == func2.file else "cross-file"
                if console:
                    console.print(
                        f"  [cyan]🔍 Candidate ({scope}): "
                        f"{func1.name} ({func1.file.name}:{func1.line}) ↔ "
                        f"{func2.name} ({func2.file.name}:{func2.line}) "
                        f"(structural {sim:.0%})[/cyan]"
                    )

                is_dup = False
                reason = f"Structurally similar ({sim:.0%})"
                suggestion = ""

                if sim >= self.AUTO_CONFIRM_THRESHOLD:
                    # Very high structural match → auto-confirm
                    is_dup = True
                    reason = (f"Near-identical code structure ({sim:.0%} AST match). "
                              f"Both functions have the same control flow, operations, "
                              f"and return pattern — only variable names differ.")
                    suggestion = "Keep one function and remove the other"
                elif self.llm_client:
                    result = await self._llm_verify(func1, func2)
                    is_dup = result.get("are_duplicates", False)
                    if is_dup:
                        reason = result.get("shared_logic_summary", "Same logic")
                        suggestion = result.get("optimization_suggestion", "")
                else:
                    # no LLM → trust structural similarity alone
                    is_dup = True

                if is_dup:
                    dup = DuplicateFunction(
                        functions=[func1, func2],
                        similarity=sim,
                        reason=reason,
                    )
                    dup.suggestion = suggestion
                    duplicates.append(dup)
                    if console:
                        console.print("    [red]⚠ Confirmed duplicate![/red]")
                else:
                    if console:
                        console.print("    [green]✓ Not a duplicate[/green]")

        return duplicates

    # ── Structural Fingerprinting ────────────────────────────────────

    def _fingerprint(self, code: str, extension: str) -> str:
        """
        Routes the source code to the appropriate language-specific fingerprinter.
        Converts raw code into a normalized, abstracted token sequence representing
        its core structural logic.
        """
        code = code.strip()
        if not code:
            return ""
        if extension == '.py':
            return self._python_fingerprint(code)
        if extension in ('.c', '.cpp', '.h', '.hpp', '.java'):
            return self._c_java_fingerprint(code)
        return code  # fallback: raw text

    def _python_fingerprint(self, code: str) -> str:
        """
        Generates a robust AST-based fingerprint for Python code.
        Walks the syntax tree and collects node types, abstracting away variable 
        and function names. Differentiates critical operators (e.g., '+' vs '*'), 
        string formatting (f-strings), and constant types (numbers vs strings) to 
        prevent false positive matches between unrelated logical domains.
        """
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return ""

        tokens = []
        for node in ast.walk(tree):
            if isinstance(node, ast.BinOp):
                tokens.append(f"BinOp_{type(node.op).__name__}")
            elif isinstance(node, ast.JoinedStr):
                tokens.append("FStr")
            elif isinstance(node, ast.Constant):
                if isinstance(node.value, str):
                    tokens.append("ConstStr")
                elif isinstance(node.value, (int, float)):
                    tokens.append("ConstNum")
                else:
                    tokens.append("Const")
            else:
                tokens.append(type(node).__name__)
        return " ".join(tokens)

    def _c_java_fingerprint(self, code: str) -> str:
        """
        Generates a fallback regex-based fingerprint for C, C++, and Java.
        Strips names and extracts an ordered sequence of strict control flow 
        and primitive type keywords.
        """
        keywords = re.findall(
            r'\b(if|else|for|while|do|switch|case|return|break|continue|'
            r'int|float|double|char|void|long|short|unsigned|bool|'
            r'class|struct|public|private|protected|static|const|'
            r'try|catch|throw|new|delete)\b',
            code
        )
        return " ".join(keywords)

    # ── Exact duplicate definitions ──────────────────────────────────

    def _find_duplicate_defs(self, tree, file_path, source: str) -> List[DuplicateFunction]:
        """
        Statically identifies identical function redefinitions within the same file and scope.
        Useful for catching copy-paste errors where a developer re-declares the same 
        function name consecutively.
        """
        source_lines = source.splitlines()
        scopes: Dict[tuple, list] = {}

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scopes.setdefault(("top", node.name), []).append(node)
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        scopes.setdefault((node.name, item.name), []).append(item)

        duplicates = []
        for (scope, name), nodes in scopes.items():
            if len(nodes) < 2:
                continue
            for i in range(len(nodes)):
                for j in range(i + 1, len(nodes)):
                    n1, n2 = nodes[i], nodes[j]
                    end1 = getattr(n1, 'end_lineno', n1.lineno + 5)
                    end2 = getattr(n2, 'end_lineno', n2.lineno + 5)
                    body1 = "\n".join(source_lines[n1.lineno - 1:end1])
                    body2 = "\n".join(source_lines[n2.lineno - 1:end2])

                    parent = scope if scope != "top" else None
                    sym1 = Symbol(
                        name=name, symbol_type=SymbolType.FUNCTION,
                        file_path=file_path, line=n1.lineno,
                        signature=f"def {name}(...)", body_code=body1,
                        parent_name=parent or "",
                    )
                    sym2 = Symbol(
                        name=name, symbol_type=SymbolType.FUNCTION,
                        file_path=file_path, line=n2.lineno,
                        signature=f"def {name}(...)", body_code=body2,
                        parent_name=parent or "",
                    )
                    dup = DuplicateFunction(
                        functions=[sym1, sym2],
                        similarity=1.0,
                        reason=f"Exact duplicate: {name}() defined twice in {file_path.name}",
                    )
                    dup.suggestion = f"Remove the duplicate definition at line {n2.lineno}"
                    duplicates.append(dup)
        return duplicates

    # ── LLM Verification ─────────────────────────────────────────────

    async def _llm_verify(self, func1: Symbol, func2: Symbol) -> Dict:
        """
        Dispatches two structurally similar functions to the LLM for deep semantic comparison.
        The LLM determines if they compute the exact same mathematical or logical result 
        despite differing naming conventions, formatting, or loop vs recursion choices.
        
        Returns:
            Dict: A dictionary containing 'are_duplicates' (bool), and optional 
                  'shared_logic_summary' and 'optimization_suggestion' strings.
        """
        if not self.llm_client:
            return {"are_duplicates": False}

        prompt = f"""You are a strict code similarity auditor. Determine if these two functions perform THE EXACT SAME TASK.

Function A — "{func1.name}":
```
{func1.body_code}
```

Function B — "{func2.name}":
```
{func2.body_code}
```

INSTRUCTIONS:
1. Describe what Function A does in one sentence.
2. Describe what Function B does in one sentence.
3. Compare: do they perform the same computation/task?
4. If they ARE duplicates, explain in 1-2 sentences WHY they are the same (what shared logic they have).
5. If they are NOT duplicates, explain WHY they differ.

RULES:
- IGNORE: variable names, function names, comments, formatting.
- Two functions that both compute `width * height` (area) with different variable names ARE duplicates.
- Two functions where one computes `a * b` (multiplication) and the other returns `a + b` (addition) are NOT duplicates.
- A function doing math (like `return w * h`) and a function building a string (like `return f"SELECT..."`) are NOT duplicates — completely different domains.
- If both check inputs then do the same math, but one uses `if a < 0 or b < 0` and the other uses two separate `if` statements, they ARE still duplicates.
- A function using iteration (a loop) and a function using recursion (calling itself) to compute the same result ARE duplicates.

        After your analysis, output your verdict as a JSON object. 
        IMPORTANT: Do NOT include any text before or after the JSON block. Output ONLY the JSON.

```json
{{
  "are_duplicates": true or false,
  "shared_logic_summary": "Short explanation",
  "optimization_suggestion": "Consolidation advice"
}}
```"""

        try:
            response = await self.llm_client.generate_completion(prompt)
            return self._parse_llm_json(response)
        except Exception:
            return {"are_duplicates": False}

    def _parse_llm_json(self, response: str) -> Dict:
        """
        Robustly extracts the JSON verdict from the LLM's raw text response.
        Handles markdown codeblocks, raw JSON objects, and falls back to text heuristics 
        if parsing fails entirely.
        """
        # 1. Look for JSON blocks
        json_blocks = re.findall(r'```json\s*(\{.*?\})\s*```', response, re.DOTALL)
        if not json_blocks:
            json_blocks = re.findall(r'```\s*(\{.*?\})\s*```', response, re.DOTALL)
        
        if json_blocks:
            for block in reversed(json_blocks):
                data = self._safe_json_load(block)
                if data and "are_duplicates" in data:
                    return data

        # 2. Look for explicit JSON strings
        matches = re.findall(r'(\{.*?"are_duplicates".*?\})', response, re.DOTALL)
        for m in reversed(matches):
            data = self._safe_json_load(m)
            if data and "are_duplicates" in data:
                return data

        # 3. Heuristic
        if '"are_duplicates": true' in response.lower():
            return {"are_duplicates": True, "shared_logic_summary": "Heuristic match", "optimization_suggestion": "N/A"}
        
        return {"are_duplicates": False}

    @staticmethod
    def _safe_json_load(text: str) -> Dict:
        """
        Parses JSON strings safely, automatically normalizing common LLM formatting quirks 
        like capitalized Python booleans ('True' -> 'true').
        """
        text = text.replace(': True', ': true').replace(': False', ': false')
        text = text.replace(':True', ':true').replace(':False', ':false')
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"are_duplicates": False}
