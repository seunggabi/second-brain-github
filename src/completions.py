"""Shell completion scripts and machine-readable help, made from the parser. They never read notes or the network."""
import argparse
import re

# Raise it when a field is removed or changes its meaning. New fields keep it.
HELP_VERSION = 1
SHELLS = ("bash", "zsh", "fish", "powershell")


def describe(parser):
    """Return every command with its arguments."""
    commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices
    kinds = {int: "integer", float: "number", str: "string", None: "string"}
    return dict(version=HELP_VERSION, commands=[dict(name=name, description=sub.description.replace("%%", "%"), arguments=[
        dict(name=a.dest.lstrip("_"), flags=list(a.option_strings), required=a.required,
             repeatable=isinstance(a, argparse._AppendAction) or a.nargs == "*",
             type="boolean" if a.nargs == 0 else kinds.get(a.type, "json"), choices=list(a.choices or []),
             help=(a.help or "").replace("%%", "%"))
        for a in sub._actions if not isinstance(a, argparse._HelpAction)]) for name, sub in commands.items()])


def script(shell, name, commands):
    """Return a completion script for a command, alias or function with this name."""
    if not re.fullmatch(r"[A-Za-z_][\w-]*", name, re.ASCII):
        raise ValueError("The name can hold letters, digits, _ and - and starts with a letter or _.")
    names, words, values = [c["name"] for c in commands], {}, {}
    for command in commands:
        words[command["name"]] = [f for a in command["arguments"] for f in a["flags"]] + [
            c for a in command["arguments"] if not a["flags"] for c in a["choices"]]
        for argument in command["arguments"]:
            if argument["flags"] and argument["type"] != "boolean":
                values.update({(command["name"], f): argument["choices"] for f in argument["flags"]})
    function = "_" + name.replace("-", "_") + "_complete"
    if shell in ("bash", "zsh"):
        # An option that takes free text offers nothing, so that the shell falls back to file names.
        cases = "\n".join([*(f"    {c}:{f}) offer='{' '.join(v)}' ;;" for (c, f), v in values.items()),
                           *(f"    {c}:*) offer='{' '.join(w)}' ;;" for c, w in words.items()),
                           f"    *) offer='{' '.join(names)}' ;;"])
        pick = f'''  for word in "${{before[@]}}"; do
    case " {' '.join(names)} " in *" $word "*) command=$word; break ;; esac
  done
  case "$command:$previous" in
{cases}
  esac'''
        if shell == "bash":
            return f'''{function}() {{
  local word command= offer= previous=${{COMP_WORDS[COMP_CWORD-1]}}
  local before=("${{COMP_WORDS[@]:1:COMP_CWORD-1}}")
{pick}
  COMPREPLY=($(compgen -W "$offer" -- "${{COMP_WORDS[COMP_CWORD]}}"))
}}
complete -o default -F {function} {name}'''
        return f'''{function}() {{
  local word command= offer= previous=${{words[CURRENT-1]}}
  local -a before; before=("${{(@)words[2,CURRENT-1]}}")
{pick}
  if [[ -n $offer ]]; then compadd -- ${{=offer}}; else _files; fi
}}
(( $+functions[compdef] )) || {{ autoload -Uz compinit && compinit -i -D }}
compdef {function} {name}'''

    def about(text):
        return text.split("\n")[0]

    if shell == "fish":
        def quote(text):
            return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
        lines = [f"complete -c {name} -e"]
        for c in commands:
            lines.append(f"complete -c {name} -n __fish_use_subcommand -f -a {c['name']} -d {quote(about(c['description']))}")
            when = f"-n '__fish_seen_subcommand_from {c['name']}'"
            for a in c["arguments"]:
                offer = f" -a '{' '.join(a['choices'])}'" if a["choices"] else ""
                for flag in a["flags"]:
                    taken = "" if a["type"] == "boolean" else " -x" if offer else " -r"
                    lines.append(f"complete -c {name} {when} -l {flag[2:]}{taken}{offer} -d {quote(about(a['help']))}")
                if offer and not a["flags"]:
                    lines.append(f"complete -c {name} {when} -f{offer}")
        return "\n".join(lines)

    def listed(items):
        return "@(" + ", ".join(f"'{i}'" for i in items) + ")"
    table = "\n".join([*(f"    '{c}' = {listed(w)}" for c, w in words.items()),
                       *(f"    '{c}:{f}' = {listed(v)}" for (c, f), v in values.items())])
    return f'''Register-ArgumentCompleter -Native -CommandName {name} -ScriptBlock {{
  param($word, $ast, $position)
  $names = {listed(names)}
  $table = @{{
{table}
  }}
  $before = @($ast.CommandElements | Select-Object -Skip 1 | Where-Object {{ $_.Extent.EndOffset -lt $position }} | ForEach-Object {{ $_.ToString() }})
  $command = $before | Where-Object {{ $names -contains $_ }} | Select-Object -First 1
  $offer = $names
  if ($command) {{
    $offer = $table[$command]
    $key = "${{command}}:$($before[-1])"
    if ($table.ContainsKey($key)) {{ $offer = $table[$key] }}
  }}
  $offer | Where-Object {{ $_ -like "$word*" }} | ForEach-Object {{ [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_) }}
}}'''
