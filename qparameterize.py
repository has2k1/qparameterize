"""
Quarto file parameterization utility.

This module provides functionality to parameterize Quarto (.qmd) files by
substituting parameter values and adding labels to code blocks.
"""

import argparse
import re
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class QuartoCodeBlock:
    """
    Represents a Quarto code block with its options.

    Attributes
    ----------
    start_pos
        Starting position in the document.
    end_pos
        Ending position in the document.
    language
        The language of the code block.
    full_text
        The complete text of the code block including fences.
    content
        Content inside the block (options + code).
    options
        Parsed options from #| directives.
    code
        Pure code without options.
    """

    start_pos: int
    end_pos: int
    language: str
    full_text: str
    content: str
    options: dict[str, Any]
    code: str

    def __str__(self):
        options = "\n".join(f"#| {k}: {v}" for k, v in self.options.items())
        options_section = f"{options}\n" if options else ""
        return f"```{{{self.language}}}\n{options_section}{self.code}\n```"

    def __copy__(self):
        from dataclasses import replace

        return replace(self, options=self.options.copy())

    @property
    def tags(self) -> str | list[str]:
        """
        Get the block tags.

        Returns
        -------
            The tags value, parsed as a list if in bracket notation.
        """
        value = self.options.get("tags", "")
        # Handle lists like "[parameters]"
        if value.startswith("[") and value.endswith("]"):
            value = [v.strip() for v in value[1:-1].split(",")]
        return value


def parse_code_blocks(content: str) -> list[QuartoCodeBlock]:
    """
    Parse all Python code blocks in the Quarto document.

    Parameters
    ----------
    content
        The Quarto document content.

    Returns
    -------
        List of parsed code blocks.
    """
    blocks = []
    # Pattern to match ```{python} ... ```
    pattern = re.compile(r"```\{python\}(.*?)```", flags=re.DOTALL)

    for match in pattern.finditer(content):
        block_content = match.group(1)
        options, code = parse_options(block_content)

        block = QuartoCodeBlock(
            start_pos=match.start(),
            end_pos=match.end(),
            language="python",
            full_text=match.group(0),
            content=block_content,
            options=options,
            code=code,
        )
        blocks.append(block)

    return blocks


def parse_options(block_content: str) -> tuple[dict[str, Any], str]:
    """
    Parse Quarto options from code block content.

    Options are lines starting with #| at the top of the block.

    Parameters
    ----------
    block_content
        The content inside a code block.

    Returns
    -------
        A tuple of (options dict, pure code string).
    """
    lines = block_content.split("\n")[1:-1]
    options = {}
    code_start = 0
    # Multline values appear on a line without a key. They are associated with the
    # previous key and we  keep track of it.
    previous_key = None

    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("#|"):
            break

        parts = stripped[2:].split(":", 1)
        if len(parts) == 2:
            key, value = parts[0].strip(), parts[1].strip()
            previous_key = key
        elif previous_key is None:
            break  # Malformed option line, treat as code
        else:
            key, value = previous_key, f"{options[previous_key]}\n{line}"

        options[key] = value
        code_start += 1

    # Code starts
    code = "\n".join(lines[code_start:])
    return options, code


def find_parameters_block(blocks: list[QuartoCodeBlock]) -> QuartoCodeBlock | None:
    """
    Find the code block with #| tags: [parameters] option.

    Parameters
    ----------
    blocks
        List of code blocks to search.

    Returns
    -------
        The parameters block, or None if not found.

    Raises
    ------
    ValueError
        If multiple parameter blocks are found.
    """
    param_blocks = []
    for block in blocks:
        if isinstance(block.tags, list) and "parameters" in block.tags:
            param_blocks.append(block)

    if len(param_blocks) == 0:
        return None
    elif len(param_blocks) > 1:
        raise ValueError("Multiple parameters blocks found. Only one is allowed.")

    return param_blocks[0]


def substitute_parameters(
    code_block: QuartoCodeBlock, params: dict[str, Any]
) -> QuartoCodeBlock:
    """
    Substitute parameter definitions in the parameters block using regex.

    Parameters
    ----------
    code_block
        The parameters code block.
    params
        Parameter key-value pairs to substitute.

    Returns
    -------
        A new block with the custom parameter definitions.
    """

    def substitute(match):
        d = match.groupdict()
        name = match.group("name")
        value = params.get(name, d["value"])
        quote = d.get("quote", "")
        return f"{name} = {quote}{value}{quote}"

    patterns = [
        # string
        re.compile(r'(?P<name>\w+)\s*=\s*(?P<quote>["\'])(?P<value>[^"\']*)(?P=quote)'),
        # number
        re.compile(r"(?P<name>\w+)\s*=\s*(?P<value>-?\d+\.?\d*)"),
        # bool
        re.compile(r"(?P<name>\w+)\s*=\s*(?P<value>True|False)"),
    ]

    new_block = copy(code_block)
    for pattern in patterns:
        new_block.code = pattern.sub(substitute, new_block.code)

    return new_block


def set_parameters(content: str, **params: str | float | bool) -> str:
    """
    Substitute parameter values in the parameters block.

    Parameters
    ----------
    content
        The Quarto document content.
    **params
        Parameter key-value pairs to substitute.

    Returns
    -------
        Modified content with parameters substituted.

    Raises
    ------
    ValueError
        If no Python code blocks or parameters block is found.
    """
    # Parse code blocks
    blocks = parse_code_blocks(content)

    if not blocks:
        raise ValueError("No Python code blocks found in file")

    # Find parameters block
    params_block = find_parameters_block(blocks)

    if params_block is None:
        raise ValueError(
            "No parameters block found. Add a code block with #| tags: [parameters]"
        )

    params_block = substitute_parameters(params_block, params)

    # Replace in content
    before = content[: params_block.start_pos]
    after = content[params_block.end_pos :]
    modified_content = f"{before}{params_block}{after}"
    return modified_content


def add_labels(content: str, base_label: str) -> str:
    """
    Add label option to all Python code blocks.

    Parameters
    ----------
    content
        The Quarto document content.
    base_label
        The base label to add to all blocks.

    Returns
    -------
        Modified content with labels added to all blocks.
    """
    # Parse code blocks
    blocks = parse_code_blocks(content)

    if not blocks:
        return content  # No blocks to label

    # Add labels to all the blocks
    for idx, block in enumerate(blocks, 1):
        # Check if block has existing label and append if present
        existing_label = block.options.get("label")
        if existing_label:
            label = f"{existing_label}--{base_label}--{idx}"
        else:
            label = f"{base_label}--{idx}"
        block.options["label"] = label

    # Rebuild content from the bottom up so that the start and end
    # positions of the blocks remain valid during the process
    modified_content = content
    for block in blocks[::-1]:
        # Replace in content
        before = modified_content[: block.start_pos]
        after = modified_content[block.end_pos :]
        modified_content = f"{before}{block}{after}"

    return modified_content


def generate_output_filename(base_filename: Path, label: str) -> Path:
    """
    Generate output filename from parameters.

    Parameters
    ----------
    base_filename
        The original filename.
    label
        The label to append.

    Returns
    -------
        New filename with label appended (e.g., file.qmd -> file--elephant-7.qmd).
    """
    path = Path(base_filename)
    new_name = Path(f"{path.stem}--{label}{path.suffix}")

    if path.parent.name:
        return path.parent / new_name
    else:
        return new_name


def parameterize(
    filename: str, output: str | None = None, **params: str | float | bool
) -> str:
    """
    Parameterize a Quarto document by substituting parameter values and adding labels.

    This is a convenience function that orchestrates both set_parameters()
    and add_labels().

    Parameters
    ----------
    filename
        Path to the .qmd file.
    output
        Output filename. If None, auto-generated from parameters.
    **params
        Parameter key-value pairs to substitute.

    Returns
    -------
        Path to the generated output file.

    Raises
    ------
    FileNotFoundError
        If input file doesn't exist.
    ValueError
        If parameters block not found or invalid.
    """
    filename = Path(filename)

    # Read the file
    content = filename.read_text()

    # Step 1: Set parameters
    content = set_parameters(content, **params)

    # Step 2: Generate label from passed in merged parameters
    base_label = "-".join(str(v) for v in params.values())

    # Step 3: Add labels to all blocks
    content = add_labels(content, base_label)

    # Write output file
    if output:
        output_filename = Path(output)
    else:
        output_filename = generate_output_filename(filename, base_label)
    output_filename.write_text(content)

    return str(output_filename)


def parse_pair(s: str) -> tuple[str, str]:
    # Accept: "k:v" and "k: v"
    if ":" not in s:
        raise argparse.ArgumentTypeError("Expected NAME:VALUE")
    k, v = s.split(":", 1)
    k, v = k.strip(), v.strip()
    if not k:
        raise argparse.ArgumentTypeError("Parameter name cannot be empty")
    return k, v


def parse_yaml(s: str) -> list[tuple[str, Any]]:
    import yaml

    path = Path(s)
    if not path.exists():
        raise argparse.ArgumentTypeError(f"YAML file not found: {s}")

    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise argparse.ArgumentTypeError(f"Invalid YAML in {s}: {e}")

    if not isinstance(data, dict):
        raise argparse.ArgumentTypeError(
            f"YAML file must contain a mapping, got {type(data).__name__}"
        )

    return list(data.items())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        prog="QParameterizer",
        description="Parameterise a quarto document",
        epilog="""
Rendering a Quarto document to HTML using the Jupyter engine does not behave
correctly when executed with multiple sets of computational parameters [1].
Figures produced during execution are written using automatically generated
filenames such as cell-output-1, cell-output-2, and similar. Consequently,
outputs generated for one parameter set overwrite those produced for
previous runs.

This parameterization approach addresses the issue by generating a separate
document in which code cells are assigned unique identifiers for each
parameter set. This ensures that execution artifacts, including figures,
are written to distinct output paths and do not conflict across runs.

1. https://quarto.org/docs/computations/parameters.html#jupyter
""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("filename")
    parser.add_argument(
        "-o", "--output",
        help="Output filename (default: auto-generated from parameters)",
    )

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "-P",
        action="append",
        type=parse_pair,
        default=[],
        help="Repeatable KEY:VALUE (e.g. -P key1:value1 -P key2:42)",
    )
    group.add_argument(
        "--execute-params",
        action="store",
        type=parse_yaml,
        default=[],
        help="YAML file with parameter values",
    )

    kwargs = {}
    args = parser.parse_args()

    if args.P:
        for name, value in args.P:
            if name in kwargs:
                raise SystemExit(f"Duplicate parameter: {name}")
            kwargs[name] = value
    else:
        kwargs = {name: value for name, value in args.execute_params}

    parameterize(args.filename, output=args.output, **kwargs)
