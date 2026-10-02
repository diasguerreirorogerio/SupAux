"""Chave PÚBLICA de verificação das licenças (não é segredo).

Vazia = versão livre: nenhuma licença é exigida. O build comercial grava aqui a chave
pública do fornecedor (rotina do GitHub: variável SUPAUX_LICENSE_PUBLIC_KEY). A chave
privada, que assina as licenças, nunca fica no repositório nem no programa.
"""
PUBLIC_KEY = ""
SERVER_URL = ""  # servidor de licenças (ativação e renovação); vazio = só por arquivo
