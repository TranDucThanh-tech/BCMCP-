# Coding Standards

This project uses the following Python conventions.

## Python style

- Follow PEP 8 for formatting and naming.
- Format source with Ruff/Black-compatible formatting.
- Use four spaces for indentation and no tabs.
- Keep lines at or below 88 characters unless an existing URL or generated
  format makes that impractical.
- Use `snake_case` for modules, functions, variables, and parameters.
- Use `PascalCase` for classes and `UPPER_SNAKE_CASE` for module constants.
- Keep public interfaces clear and avoid abbreviations unless they are established
  domain terms (for example, `BCMProblem`).

## Imports

- Separate standard-library, third-party, and first-party imports by a blank
  line.
- Import the package through the existing `src` namespace.
- Sort imports lexically within each group.
- Avoid wildcard imports.
- Package `__init__.py` exports and plugin registration imports may use a comment
  explaining that intentional side-effect import.

## Type hints

- Add type hints to public classes and public methods.
- Type hints should describe the accepted values and returned objects; avoid
  `Any` unless the external API genuinely requires it.
- Use built-in collection generics and union syntax supported by the project's
  Python version.
- Private helpers do not require annotations when they are self-explanatory,
  but annotations are preferred for non-trivial transformations.

## Documentation

- Use PEP 257 docstrings for modules, public classes, public methods, and
  public functions.
- Use Google-style sections:
  - `Args:`
  - `Returns:`
  - `Raises:`
  - `Attributes:`
- Keep summary lines concise and imperative or descriptive.
- Do not document obvious implementation details.
- Existing domain comments and algorithm explanations should be retained when
  they communicate intent or preserve maintainability.

## Structure and implementation

- Place imports, module documentation, constants, public types/classes, and
  private helpers in that order.
- Keep functions focused on one responsibility.
- Use descriptive names and avoid redundant wrapper variables.
- Preserve public interfaces and existing algorithmic behavior.
- Prefer direct, readable implementation over unnecessary abstractions.
- Meaningful comments explain why a decision is made; comments should not
  restate the following line.
