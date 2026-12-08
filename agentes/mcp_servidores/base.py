"""Servidor MCP da base de conhecimento. Só recursos (não ferramentas): lidos quando a intenção pede."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

TEXTOS = {
    "endereco": (
        "Endereço (fictício): Rua das Acácias, 100, sala 12, Centro, Feira de Santana (BA). "
        "Perto da praça da matriz. Tem acesso para cadeira de rodas."
    ),
    "horarios": (
        "Atendimento da equipe: segunda a sexta, das 8h às 18h. Este WhatsApp responde a qualquer hora com a "
        "assistente virtual; pedidos fora do horário são vistos pela equipe no próximo dia útil."
    ),
    "politicas": (
        "Como funciona: o escritório atende só direito previdenciário (INSS): aposentadorias, BPC/LOAS, auxílio "
        "por incapacidade, pensão por morte e revisões. A primeira conversa com o advogado serve para entender o "
        "caso; os honorários são explicados nela, em contrato escrito, normalmente como percentual dos valores "
        "atrasados recebidos ao final. Ninguém pode prometer resultado. Dados de um cliente só são passados ao "
        "próprio cliente ou a quem ele autorizou no cadastro."
    ),
    "golpes": (
        "Aviso sobre golpes: o escritório NUNCA pede PIX, depósito, senha ou código por WhatsApp para liberar "
        "processo, alvará ou benefício. O único número oficial é este. Se alguém pedir pagamento em nome do "
        "escritório por outro número, não pague, não mande dados, bloqueie o número e registre boletim de "
        "ocorrência pela internet. Avise o escritório por aqui."
    ),
}


def criar(caminho: str | None = None) -> MCPServer:
    srv = MCPServer("base", instructions="Base de conhecimento do escritório (recursos).")
    def leitor(texto: str):
        def ler() -> str:
            return texto

        return ler

    for chave, texto in TEXTOS.items():
        srv.resource(f"base://{chave}", name=chave, mime_type="text/plain",
                     description=f"Base do escritório: {chave}")(leitor(texto))
    return srv


if __name__ == "__main__":
    criar().run("stdio")
