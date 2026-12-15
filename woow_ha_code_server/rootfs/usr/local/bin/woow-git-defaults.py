"""Render the code-server container's Git system layer. Never write user config."""
import re
import sys
import unicodedata


def render(name, email):
    name, email = name.strip(), email.strip()
    for value in (name, email):
        if any(c in '"\\;<>' or unicodedata.category(c) in {'Cc', 'Cf', 'Cs', 'Zl', 'Zp'}
               for c in value):
            raise ValueError('invalid character in Git identity')
    if '#' in name or len(name) > 100:
        raise ValueError('invalid Git name (max 100 characters)')
    if email and (len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+', email)):
        raise ValueError('invalid Git email')
    # System scope preserves Git's usual global, repository and environment overrides.
    lines = ['[include]', '\tpath = /etc/gitconfig', '[user]']
    if name:
        lines.append(f'\tname = "{name}"')
    if email:
        lines.append(f'\temail = "{email}"')
    return '\n'.join(lines)


if __name__ == '__main__':
    try:
        print(render(*sys.argv[1:]))
    except ValueError as error:
        sys.exit(str(error))
