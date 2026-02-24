import networkx as nx
from pathlib import Path
from typing import List, Dict, Any, Set
from core.symbol_table import SymbolTableBuilder, Symbol as STSymbol, SymbolType as STSymbolType
from core.ast_parser import StructuralParser

class StructuralAnalyzer:
    """
    Main analyzer that coordinates parsing and structural analysis:
    - Cross-file Symbol Table (Definitions)
    - Global Usage Tracking (References)
    - Call Graph (Function cycles)
    - Dependency Graph (Import cycles)
    """
    
    def __init__(self):
        """
        Initializes the StructuralAnalyzer.
        Sets up the AST parser, symbol table builder, and directed graphs 
        for call hierarchies and module dependencies.
        """
        self.parser = StructuralParser()
        self.symbol_table = SymbolTableBuilder()
        self.call_graph = nx.DiGraph()
        self.dependency_graph = nx.DiGraph()
        self.file_data_map = {} # path -> parser output

    def analyze_codebase(self, files: List[Path]) -> Dict[str, Any]:
        """
        Runs a full structural analysis on a provided list of source files.
        Collects definitions (classes, functions, variables) to populate the global
        symbol table, tracks identifiers, and builds the import dependency graph.
        Finally, executes a suite of structural checks including cycle detection,
        dead code detection, and unused variable analysis.
        
        Args:
            files (List[Path]): A list of file paths to be analyzed.
            
        Returns:
            Dict[str, Any]: A dictionary containing the populated symbol table,
                            function cycles, detected dead code, unused variables,
                            and raw parse data.
        """
        print(f"Analysing {len(files)} files structurally...")
        
        all_identifiers_global = [] 
        
        # 1. Parse all files and collect definitions
        for file_path in files:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    code = f.read()
                
                ext = file_path.suffix.lower()
                lang = "python" if ext == ".py" else ("java" if ext == ".java" else "c/cpp")
                
                data = self.parser.parse(code, file_path)
                self.file_data_map[str(file_path)] = data
                module_name = file_path.stem
                
                # Extract symbols and populate SymbolTableBuilder
                for func in data.get("functions", []):
                    sym = STSymbol(
                        name=func["name"],
                        symbol_type=STSymbolType.FUNCTION,
                        file_path=file_path,
                        line=func["line"],
                        signature=func.get("signature", ""),
                        body_code=func.get("body_code", ""),
                        parent_name=func.get("parent_class", "")
                    )
                    self.symbol_table.add_symbol(sym, module_name)
                    # Register nodes in call graph
                    self.call_graph.add_node(sym.qualified_name)
                    
                for cls in data.get("classes", []):
                    sym = STSymbol(
                        name=cls["name"],
                        symbol_type=STSymbolType.CLASS,
                        file_path=file_path,
                        line=cls["line"],
                        signature=f"class {cls['name']}"
                    )
                    self.symbol_table.add_symbol(sym, module_name)
                
                for var in data.get("variables", []):
                    # We don't have a special type for globals in STSymbolType, use VARIABLE
                    sym = STSymbol(
                        name=var["name"],
                        symbol_type=STSymbolType.VARIABLE, # Assuming it exists in core.symbol_table
                        file_path=file_path,
                        line=var["line"],
                        signature=var["name"]
                    )
                    self.symbol_table.add_symbol(sym, module_name)

                # Track usage identifiers for cross-file variable analysis
                for id_name in data.get("identifiers", []):
                    all_identifiers_global.append(id_name)
                
                # Track imports for dependency graph
                for imp in data.get("imports", []):
                    module_name_imp = imp.get("module") or (imp["names"][0] if imp.get("names") else "")
                    if module_name_imp:
                        self.dependency_graph.add_edge(file_path.name, module_name_imp)

            except Exception as e:
                print(f"Error parsing {file_path}: {e}")
        
        # Sync raw_data alias for detection methods
        self.raw_data = self.file_data_map
        
        # 2. Run Structural Checks (using the fully populated symbol table)
        
        # Cycle Detection
        function_cycles = self._detect_function_cycles(self.symbol_table)
        
        # Dead Code
        dead_code = self._detect_dead_code(self.symbol_table)
        
        # Unused Variables
        unused_vars = self._detect_unused_variables(self.symbol_table)
        
        return {
            "symbol_table_object": self.symbol_table,
            "circular_dependencies": [], # File-level, handled by main.py or separate logic
            "function_cycles": function_cycles,
            "dead_code": dead_code,
            "unused_variables": unused_vars,
            "raw_data": self.file_data_map
        }

    def _build_import_graph(self) -> Dict[str, Set[str]]:
        """
        Maps file paths to the names of the modules or files they import.
        This includes both standard 'import x' and 'from x import y' patterns.
        
        Returns:
            Dict[str, Set[str]]: A mapping where keys are file paths and values 
                                 are sets of imported module/item names.
        """
        graph = {} # {str(file_path): set(imported_names)}
        
        for file_path, data in self.raw_data.items():
            imports = set()
            for imp in data.get("imports", []):
                # Handle 'from x import y' and 'import x'
                if imp["module"]:
                    imports.add(imp["module"])
                for name in imp["names"]:
                    if not imp["module"]:
                        imports.add(name)
            graph[file_path] = imports
            
        return graph

    def _collect_definitions(self) -> Dict[str, Dict]:
        """
        Aggregates all function and class definitions across the analyzed codebase.
        Extracts names from the raw parser data for each file.
        
        Returns:
            Dict[str, Dict]: A dictionary mapping file paths to dictionaries containing
                             lists of 'functions' and 'classes' defined in that file.
        """
        defs = {} 
        for file_path, data in self.raw_data.items():
            fname = Path(file_path).name
            defs[file_path] = {
                "functions": [f["name"] for f in data["functions"]],
                "classes": [c["name"] for c in data["classes"]]
            }
        return defs

    def _detect_cycles(self, graph: Dict[str, Set[str]]) -> List[List[str]]:
        """
        Detects circular import dependencies within the specified graph.
        Leverages networkx.simple_cycles() for efficient detection. Maps imported
        module names back to known file stems to establish file-to-file relationships.
        
        Args:
            graph (Dict[str, Set[str]]): The import graph mapped by _build_import_graph.
            
        Returns:
            List[List[str]]: A list of circular dependency paths, where each path is a 
                             list of filenames involved in the cycle.
        """
        # Build a file-name-keyed DiGraph.
        # Map import names back to known file stems so edges are file → file.
        stem_to_file = {Path(p).stem: p for p in graph.keys()}

        G = nx.DiGraph()
        for file_path, imports in graph.items():
            for imp in imports:
                # Resolve the import to a file in the scanned set if possible
                target = stem_to_file.get(imp)
                if target and target != file_path:
                    G.add_edge(file_path, target)

        cycles = []
        for cycle in nx.simple_cycles(G):
            clean_cycle = [Path(p).name for p in cycle]
            cycles.append(clean_cycle)

        return cycles

    def _detect_function_cycles(self, symbol_builder: SymbolTableBuilder) -> List[List[STSymbol]]:
        """
        Identifies circular function call dependencies, detecting both direct and 
        mutual recursion across the codebase. Builds a precise call graph by resolving 
        method invocations (e.g., self, super, class methods) to their corresponding 
        Symbol objects. Uses networkx for cycle detection to bypass recursion limits.
        
        Args:
            symbol_builder (SymbolTableBuilder): The fully populated symbol table 
                                                 containing project definitions.
            
        Returns:
            List[List[STSymbol]]: A list of unique function cycles, where each cycle 
                                  is represented as a list of STSymbol objects.
        """
        # Build class hierarchy: class_name -> [base_class_names]
        class_bases = {}  # class_name -> list of base class names
        class_methods = {}  # class_name -> {method_name: Symbol}
        
        for data in self.raw_data.values():
            for cls in data.get("classes", []):
                class_bases[cls["name"]] = cls.get("bases", [])
                class_methods[cls["name"]] = {}
        
        # Populate class_methods from symbols
        for qname, sym in symbol_builder.symbols.items():
            if sym.type == STSymbolType.FUNCTION and sym.parent_name:
                if sym.parent_name not in class_methods:
                    class_methods[sym.parent_name] = {}
                class_methods[sym.parent_name][sym.name] = sym
        
        # Build standalone functions map: (file, name) -> Symbol
        standalone_map = {}
        for qname, sym in symbol_builder.symbols.items():
            if sym.type == STSymbolType.FUNCTION and not sym.parent_name:
                key = (str(sym.file), sym.name)
                standalone_map[key] = sym
        
        def resolve_call(call_info, caller_sym):
            """Resolve a call to its target Symbol(s) based on receiver context."""
            call_name = call_info["name"]
            receiver = call_info.get("receiver")
            
            if receiver == "self":
                # self.method() -> method in the same class
                if caller_sym.parent_name and caller_sym.parent_name in class_methods:
                    target = class_methods[caller_sym.parent_name].get(call_name)
                    return [target] if target else []
            
            elif receiver == "super":
                # super().method() -> method in parent class
                if caller_sym.parent_name and caller_sym.parent_name in class_bases:
                    for base_name in class_bases[caller_sym.parent_name]:
                        if base_name in class_methods:
                            target = class_methods[base_name].get(call_name)
                            if target:
                                return [target]
                return []
            
            elif receiver is not None:
                # ClassName.method() -> method in that specific class
                if receiver in class_methods:
                    target = class_methods[receiver].get(call_name)
                    return [target] if target else []
                return []
            
            else:
                # Bare call: foo() -> same-file standalone function first
                key = (str(caller_sym.file), call_name)
                target = standalone_map.get(key)
                if target:
                    return [target]
                # Fallback: any standalone function with that name (cross-file)
                results = []
                for (fpath, name), sym in standalone_map.items():
                    if name == call_name:
                        results.append(sym)
                return results
        
        # Build graph: Symbol -> [Symbol]
        graph = {}
        for qname, sym in symbol_builder.symbols.items():
            if sym.type != STSymbolType.FUNCTION:
                continue
            
            graph[sym] = []
            
            file_data = self.raw_data.get(str(sym.file))
            if not file_data:
                continue
            
            func_data = next(
                (f for f in file_data["functions"]
                 if f["name"] == sym.name and f["line"] == sym.line),
                None
            )
            if not func_data:
                continue
            
            for call_info in func_data.get("calls_detailed", []):
                targets = resolve_call(call_info, sym)
                for target in targets:
                    if target and target != sym or (target == sym and call_info.get("receiver") != "super"):
                        graph[sym].append(target)
        
        # Build a networkx DiGraph from the Symbol → [Symbol] graph and
        # use nx.simple_cycles() — avoids recursion limits and manual dedup.
        G = nx.DiGraph()
        # Map qualified_name → Symbol for result reconstruction
        qname_to_sym = {}
        for sym, neighbors in graph.items():
            qname_to_sym[sym.qualified_name] = sym
            G.add_node(sym.qualified_name)
            for nb in neighbors:
                if nb and nb is not sym:
                    qname_to_sym[nb.qualified_name] = nb
                    G.add_edge(sym.qualified_name, nb.qualified_name)

        unique_cycles = []
        for cycle_qnames in nx.simple_cycles(G):
            cycle_syms = [qname_to_sym[qn] for qn in cycle_qnames if qn in qname_to_sym]
            if cycle_syms:
                unique_cycles.append(cycle_syms)

        return unique_cycles

    def _detect_dead_code(self, symbol_builder: SymbolTableBuilder) -> List[Dict]:
        """
        Identifies functions and methods that are defined but never called 
        anywhere within the analyzed codebase. Automatically skips Python dunder 
        methods, main/test functions, and functions wrapped with decorators 
        (which may be implicitly invoked by frameworks).
        
        Args:
            symbol_builder (SymbolTableBuilder): The fully populated symbol table.
            
        Returns:
            List[Dict]: A list of Symbol objects representing the detected dead code.
        """
        # Collect ALL calls from ALL files
        all_calls = set()
        for data in self.raw_data.values():
            for call in data.get("calls", []):
                all_calls.add(call)
        
        # Collect decorated function names — these are called by frameworks implicitly
        decorated_funcs = set()
        for data in self.raw_data.values():
            for func in data.get("functions", []):
                if func.get("decorators"):
                    decorated_funcs.add(func["name"])
        
        dead = []
        for qname, symbol in symbol_builder.symbols.items():
            # Only check functions and methods
            if symbol.type != STSymbolType.FUNCTION:
                continue
            
            # Skip ALL dunder methods (__init__, __del__, __str__, __repr__, etc.)
            if symbol.name.startswith("__") and symbol.name.endswith("__"):
                continue
            
            # Skip main/test functions
            if "test" in symbol.name.lower() or "main" in symbol.name.lower():
                continue
            
            # Skip decorated functions (called by frameworks: @property, @route, etc.)
            if symbol.name in decorated_funcs:
                continue
            
            # Check if this function name appears in ANY call across ALL files
            if symbol.name not in all_calls:
                dead.append(symbol)
        
        return dead

    def _detect_unused_variables(self, symbol_builder: SymbolTableBuilder) -> List[Dict]:
        """
        Detects local and global variables that are assigned a value but subsequently 
        never read or accessed. Tracks usages across file scopes and cross-file imports 
        (to prevent false positives for exported globals) utilizing Python's AST module.
        Excludes parameters, ignored variables (starting with '_'), and dunder names.
        
        Args:
            symbol_builder (SymbolTableBuilder): The populated symbol table (used for contextual data).
            
        Returns:
            List[Dict]: A list of dictionaries detailing unused variables, including 
                        their defining file, line number, scoped name, and variable type.
        """
        import ast
        
        unused = []
        
        # First pass: collect all names imported by any file (cross-file usage)
        cross_file_used = set()
        for file_path_str, data in self.raw_data.items():
            for imp in data.get("imports", []):
                for name in imp.get("names", []):
                    cross_file_used.add(name)
        
        for file_path_str, data in self.raw_data.items():
            fpath = Path(file_path_str)
            mod_name = fpath.stem
            
            try:
                with open(fpath, 'r', encoding='utf-8') as f:
                    code = f.read()
                tree = ast.parse(code)
            except:
                continue
            
            # Track assignments with line numbers and all usages per scope
            class UsageVisitor(ast.NodeVisitor):
                def __init__(self):
                    self.scope_stack = ["global"]
                    # scope -> {name: line_number}
                    self.assigns = {"global": {}}
                    # scope -> set of used names
                    self.usages = {"global": set()}
                    # Track function parameter names to exclude them
                    self.params = {"global": set()}
                
                @property
                def scope(self):
                    return self.scope_stack[-1]
                
                def visit_FunctionDef(self, node):
                    scope_name = node.name
                    self.scope_stack.append(scope_name)
                    self.assigns[scope_name] = {}
                    self.usages[scope_name] = set()
                    self.params[scope_name] = set()
                    
                    # Mark function parameters as params (not unused variables)
                    for arg in node.args.args:
                        self.params[scope_name].add(arg.arg)
                    if node.args.vararg:
                        self.params[scope_name].add(node.args.vararg.arg)
                    if node.args.kwarg:
                        self.params[scope_name].add(node.args.kwarg.arg)
                    
                    self.generic_visit(node)
                    self.scope_stack.pop()
                
                visit_AsyncFunctionDef = visit_FunctionDef
                
                def visit_Name(self, node):
                    if isinstance(node.ctx, ast.Store):
                        self.assigns[self.scope][node.id] = node.lineno
                    elif isinstance(node.ctx, (ast.Load, ast.Del)):
                        self.usages[self.scope].add(node.id)
                    self.generic_visit(node)
            
            visitor = UsageVisitor()
            visitor.visit(tree)
            
            # Check globals: unused if not used in same file AND not imported by other files
            for name, line in visitor.assigns["global"].items():
                # Skip dunder names
                if name.startswith("__") and name.endswith("__"):
                    continue
                # Skip _ prefix (deliberately unused)
                if name.startswith("_"):
                    continue
                # Check usage in global scope
                if name in visitor.usages["global"]:
                    continue
                # Check usage in any local scope within same file
                used_locally = False
                for scope, usage_set in visitor.usages.items():
                    if scope != "global" and name in usage_set:
                        used_locally = True
                        break
                if used_locally:
                    continue
                # Check cross-file usage (imported by other files)
                if name in cross_file_used:
                    continue
                
                unused.append({
                    "file": fpath.name,
                    "line": line,
                    "name": name,
                    "type": "global_variable"
                })
            
            # Check locals: unused if assigned but never loaded in same scope
            for scope, assigns in visitor.assigns.items():
                if scope == "global":
                    continue
                usages = visitor.usages.get(scope, set())
                params = visitor.params.get(scope, set())
                for name, line in assigns.items():
                    # Skip parameters
                    if name in params:
                        continue
                    # Skip _ prefix
                    if name.startswith("_"):
                        continue
                    # Skip dunder
                    if name.startswith("__") and name.endswith("__"):
                        continue
                    if name not in usages:
                        unused.append({
                            "file": fpath.name,
                            "line": line,
                            "name": f"{scope}.{name}",
                            "type": "local_variable"
                        })
        
        return unused

