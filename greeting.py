def hello(name):
    """Greet a trimmed name; use World when it is blank."""
    clean_name = name.strip() or "World"
    return f"Hello, {clean_name}!"
