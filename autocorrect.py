"""Small offline correction rules; suggestions must be reviewed before use."""

import io
import ast
import builtins
import keyword
import re
import tokenize


TYPOS = {
    "Python": {"prnit": "print", "pritn": "print", "inptu": "input", "rnage": "range",
               "improt": "import", "retrun": "return", "retun": "return",
               "esle": "else", "Flase": "False", "Ture": "True"},
    "Java": {"publci": "public", "staitc": "static", "staic": "static",
             "retrun": "return", "retun": "return", "pritnln": "println", "prnitln": "println", "prinltn": "println",
             "Sytem": "System", "Stirng": "String", "flase": "false", "ture": "true"},
    "C": {"retrun": "return", "retun": "return", "prinft": "printf", "pritnf": "printf",
          "scnaf": "scanf", "scafn": "scanf", "esle": "else", "whlie": "while"},
}
LANGUAGE_KEYWORDS = {
    "Python": set(keyword.kwlist),
    "Java": set("abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for if implements import instanceof int interface long native new package private protected public record return sealed short static strictfp super switch synchronized this throw throws transient try var void volatile while".split()),
    "C": set("auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while _Bool _Complex _Atomic".split()),
}
COMMON_NAMES = {
    "Python": set(dir(builtins)) | {name for kind in (str, list, dict, tuple, set)
                                    for name in dir(kind) if not name.startswith("_")},
    "Java": set("String Integer Long Double Float Character Boolean Object Scanner System List ArrayList Map HashMap Set HashSet Math StringBuilder Arrays Collections Exception RuntimeException out err in println print printf next nextLine nextInt nextLong nextDouble hasNext hasNextInt close length size charAt substring equals equalsIgnoreCase compareTo toString valueOf parseInt parseLong parseDouble add get set put contains containsKey remove isEmpty sort append toArray split trim toLowerCase toUpperCase max min abs sqrt pow main args".split()),
    "C": set("printf scanf fprintf fscanf sprintf snprintf sscanf puts putchar getchar fgets fputs fopen fclose fread fwrite malloc calloc realloc free strlen strcmp strncmp strcpy strncpy strcat strchr strstr memcpy memmove memset atoi atof strtol strtod qsort abs sqrt pow size_t NULL stdin stdout stderr main".split()),
}
LEXER = re.compile(r'"""[\s\S]*?(?:"""|\Z)|/\*[\s\S]*?(?:\*/|\Z)|//[^\n]*|'
                   r'"(?:\\[\s\S]|[^"\\])*?(?:"|\Z)|\'(?:\\[\s\S]|[^\'\\])*?(?:\'|\Z)|'
                   r'(?P<name>\b[A-Za-z_]\w*\b)')


def _blank(match):
    return "".join("\n" if char == "\n" else " " for char in match.group())


def _without_directives(source):
    return re.sub(r"(?m)^[ \t]*\#(?:[^\n]*\\\r?\n)*[^\n]*", _blank, source)


def _unfinished_literal(source):
    for match in LEXER.finditer(source):
        value = match.group()
        if value.startswith("/*") and not value.endswith("*/"):
            return True
        if value.startswith('"""'):
            if len(value) < 6 or not value.endswith('"""'):
                return True
        elif value.startswith(('"', "'")):
            quote = re.escape(value[0])
            if not re.fullmatch(quote + r"(?:\\[\s\S]|[^" + quote + r"\\])*" + quote, value):
                return True
    return False


def _one_typo(left, right):
    """One insertion, deletion, substitution, case error, or adjacent swap."""
    if left == right or abs(len(left)-len(right)) > 1:
        return False
    if left.casefold() == right.casefold():
        return True
    if len(left) == len(right):
        differences = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
        if len(differences) == 1:
            return True
        return (len(differences) == 2 and differences[1] == differences[0]+1
                and left[differences[0]] == right[differences[1]]
                and left[differences[1]] == right[differences[0]])
    shorter, longer = sorted((left, right), key=len)
    for position, character in enumerate(shorter):
        if character != longer[position]:
            return shorter[position:] == longer[position+1:]
    return True


def _declared_names(language, source, names):
    declared = set()
    if language == "Python":
        try:
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    declared.add(node.id)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    declared.add(node.name)
                elif isinstance(node, ast.arg):
                    declared.add(node.arg)
                elif isinstance(node, ast.alias):
                    declared.add(node.asname or node.name.split('.')[0])
        except (SyntaxError, RecursionError):
            pass
    for index, (start, end, name) in enumerate(names):
        previous = names[index-1][2] if index else ""
        after = source[end:]
        if (re.match(r"\s*(?:=(?!=)|:=)", after)
                or language == "Python" and previous in {"for", "as"}
                or previous in {"def", "class", "interface", "enum", "record", "struct", "union"}
                or previous in {"int", "float", "double", "char", "String", "boolean", "long", "short", "byte", "void", "var", "size_t"}):
            declared.add(name)
    return declared


def _repair_delimiters(language, source):
    notes, edits, stack = [], [], []
    pairs = {"(": ")", "[": "]", "{": "}"}
    if language == "Python":
        # The Python parser identifies the broken line; valid multiline expressions stay intact.
        for _ in range(12):
            try:
                compile(source, "<autocorrect>", "exec")
                break
            except SyntaxError as exc:
                mismatch = re.search(r"opening parenthesis '([\(\[\{])'", exc.msg)
                if "does not match" in exc.msg and mismatch and exc.lineno and exc.offset:
                    lines = source.splitlines(keepends=True)
                    line, position = lines[exc.lineno-1], exc.offset-1
                    expected = pairs[mismatch[1]]
                    if position < len(line) and line[position] in ")]" and expected in ")]":
                        lines[exc.lineno-1] = line[:position] + expected + line[position+1:]
                        source = "".join(lines)
                        notes.append(f"Line {exc.lineno}: use {expected} to close bracket")
                        continue
                if "was never closed" not in exc.msg or not exc.lineno:
                    break
                lines = source.splitlines(keepends=True)
                line = lines[exc.lineno-1]
                opened, position, malformed = [], 0, False
                try:
                    for token in tokenize.generate_tokens(io.StringIO(line.lstrip()).readline):
                        if token.type == tokenize.ERRORTOKEN and not token.string.isspace():
                            malformed = True
                            break
                        if token.type == tokenize.COMMENT:
                            break
                        if token.type == tokenize.OP:
                            if token.string in pairs:
                                opened.append(token.string)
                            elif token.string in pairs.values():
                                if not opened or pairs[opened.pop()] != token.string:
                                    malformed = True
                                    break
                        if token.type not in {tokenize.NL, tokenize.NEWLINE, tokenize.ENDMARKER}:
                            position = len(line)-len(line.lstrip())+token.end[1]
                except (tokenize.TokenError, IndentationError):
                    pass
                if malformed or not opened or not position or line[:position].rstrip().endswith((",", "\\", "+", "=")):
                    break
                closing = "".join(pairs[char] for char in reversed(opened))
                lines[exc.lineno-1] = line[:position] + closing + line[position:]
                source = "".join(lines)
                notes.append(f"Line {exc.lineno}: add missing {closing}")
            except RecursionError:
                break
        return source, notes
    masked = LEXER.sub(lambda m: m.group() if m.lastgroup == "name" else _blank(m), source)
    if language == "C":
        masked = _without_directives(masked)
    for position, char in enumerate(masked):
        closing = ""
        if char == ";":
            while stack and stack[-1][0] in "([" and stack[-1][1] != "for":
                closing += pairs[stack.pop()[0]]
        elif char == "{" and stack and stack[-1][0] == "(" and stack[-1][1] in {"if", "for", "while", "switch", "catch", "synchronized"}:
            closing = pairs[stack.pop()[0]]
        if closing:
            edits.append((position, position, closing))
            notes.append(f"Line {source.count(chr(10), 0, position)+1}: add missing {closing}")
        if char in pairs:
            previous = re.search(r"([A-Za-z_]\w*)\s*$", masked[:position]) if char == "(" else None
            stack.append((char, previous[1] if previous else ""))
        elif char in pairs.values():
            if not stack:
                return source, []
            expected = pairs[stack.pop()[0]]
            if char != expected:
                if char not in ")]" or expected not in ")]":
                    return source, []
                edits.append((position, position+1, expected))
                notes.append(f"Line {source.count(chr(10), 0, position)+1}: use {expected} to close bracket")
    for start, end, replacement in reversed(edits):
        source = source[:start] + replacement + source[end:]
    if stack and all(char == "{" for char, _ in stack):
        source += ("" if source.endswith("\n") else "\n") + "}\n" * len(stack)
        notes.append(f"Add {len(stack)} missing closing brace(s)")
    return source, notes


def suggest_corrections(language: str, source: str) -> tuple[str, list[str]]:
    if language not in TYPOS:
        raise ValueError("Choose Python, Java, or C.")
    if not source.strip() or len(source) > 60_000:
        raise ValueError("Enter code between 1 and 60,000 characters.")
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    names = []
    if language == "Python":
        fstring_depth = 0
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type == tokenize.ERRORTOKEN and not token.string.isspace():
                    break
                kind = tokenize.tok_name[token.type]
                if kind == "FSTRING_START":
                    fstring_depth += 1
                if token.type == tokenize.NAME and not fstring_depth:
                    names.append((offsets[token.start[0]-1]+token.start[1],
                                  offsets[token.end[0]-1]+token.end[1], token.string))
                if kind == "FSTRING_END":
                    fstring_depth -= 1
        except (tokenize.TokenError, IndentationError):
            pass
    else:
        tokens_source = _without_directives(source) if language == "C" else source
        names = [(m.start(), m.end(), m.group()) for m in LEXER.finditer(tokens_source) if m.lastgroup == "name"]

    # shortcut: declarations are protected across the file; use a language server for scope-aware suggestions.
    declared = _declared_names(language, source, names)
    vocabulary = LANGUAGE_KEYWORDS[language] | COMMON_NAMES[language] | declared
    by_length = {}
    for word in vocabulary:
        by_length.setdefault(len(word), []).append(word)
    guesses = {}
    edits, notes = [], []
    for start, end, name in names:
        replacement = TYPOS[language].get(name)
        if not replacement and name not in vocabulary and len(name) >= 3:
            type_position = language != "Python" and bool(re.match(r"\s+[A-Za-z_]\w*\s*(?:[=;,)\[])", source[end:]))
            cache_key = (name, type_position)
            if cache_key not in guesses:
                candidates = [word for size in range(len(name)-1, len(name)+2)
                              for word in by_length.get(size, []) if _one_typo(name, word)]
                if type_position:
                    candidates = [word for word in candidates if word in {
                        "int", "long", "short", "float", "double", "char", "byte", "boolean", "bool", "String", "void", "size_t"}]
                if language != "Python" and "for" in candidates:
                    header = re.match(r"\s*\(([^)]*)\)", source[end:])
                    if not header or header[1].count(";") != 2:
                        candidates.remove("for")
                guesses[cache_key] = candidates[0] if len(candidates) == 1 else None
            replacement = guesses[cache_key]
        if replacement and name not in declared:
            # Leave preprocessor directives (including macro names) untouched.
            line_start = source.rfind("\n", 0, start) + 1
            if language == "C" and source[line_start:start].lstrip().startswith("#"):
                continue
            edits.append((start, end, replacement))
            notes.append(f"Line {source.count(chr(10), 0, start)+1}: {name} → {replacement}")
    corrected = source
    for start, end, replacement in reversed(edits):
        corrected = corrected[:start] + replacement + corrected[end:]

    if language != "Python" and _unfinished_literal(corrected):
        return corrected, notes
    corrected, bracket_notes = _repair_delimiters(language, corrected)
    notes.extend(bracket_notes)

    if language == "Python":
        for _ in range(12):
            try:
                compile(corrected, "<autocorrect>", "exec")
                break
            except SyntaxError as exc:
                if exc.msg != "expected ':'" or not exc.lineno:
                    break
                updated = corrected.splitlines(keepends=True)
                line = updated[exc.lineno-1]
                # The parser identifies the missing colon; tokenize locates any trailing comment.
                comment = len(line.rstrip("\r\n"))
                try:
                    for token in tokenize.generate_tokens(io.StringIO(line.lstrip()).readline):
                        if token.type == tokenize.COMMENT:
                            comment = len(line)-len(line.lstrip())+token.start[1]
                            break
                except (tokenize.TokenError, IndentationError):
                    pass
                position = len(line[:comment].rstrip())
                if not position or line[position-1] == ":":
                    break
                updated[exc.lineno-1] = line[:position] + ":" + line[position:]
                corrected = "".join(updated)
                notes.append(f"Line {exc.lineno}: add missing colon")
            except RecursionError:
                break
    else:
        # shortcut: only single-line returns, declarations and calls; leave complex syntax to the compiler.
        masked = LEXER.sub(lambda m: m.group() if m.lastgroup == "name" else _blank(m), corrected)
        if language == "C":
            masked = _without_directives(masked)
        updated = corrected.splitlines(keepends=True)
        masked_lines = masked.splitlines()
        for number, code in enumerate(masked_lines):
            code = code.strip()
            if (not code or code.startswith("#") or code.endswith((";", "{", "}", ":", "\\"))
                    or any(char in code for char in "{}") or code.count("(") != code.count(")")):
                continue
            following = next((line.strip() for line in masked_lines[number+1:] if line.strip()), "")
            if following.startswith("{"):
                continue
            raw = updated[number]
            active = [i for i, char in enumerate(masked_lines[number]) if not char.isspace()]
            position = active[-1]+1
            for match in LEXER.finditer(raw):
                if match.group().startswith(('"', "'")):
                    position = max(position, match.end())
            if raw[position-1] in "+-*/%=|&^,?.":
                continue
            if (re.match(r"^return\b", code)
                    or re.fullmatch(r"(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*\s*\(.*\)", code)
                    and not re.match(r"(?:if|for|while|switch|catch|synchronized)\b", code)
                    or re.match(r"^(?:(?:const|static|final|unsigned|signed)\s+)*(?:int|float|double|char|long|short|boolean|String)\s+\w+\s*=", code)):
                updated[number] = raw[:position] + ";" + raw[position:]
                notes.append(f"Line {number+1}: add missing semicolon")
        corrected = "".join(updated)
    return corrected, notes
