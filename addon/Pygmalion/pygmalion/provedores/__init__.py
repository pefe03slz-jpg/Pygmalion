from .modelos import MODELOS


def criar_provedor(chave, modelo):
    if MODELOS[modelo].provedor == "opencode":
        from .opencode import OpenCodeProvedor

        return OpenCodeProvedor(chave, modelo)
    from .claude import ClaudeProvedor

    return ClaudeProvedor(chave, modelo)
