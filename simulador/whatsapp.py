"""WhatsApp simulado, imitando as regras da Cloud API da Meta.

- Webhook com eventos ``text``, ``audio``, ``image``, ``document`` e ``button_reply``.
- Duplicatas (mesmo ``message_id``) são ignoradas.
- Janela de atendimento: 24 h a partir da última mensagem do cliente.
- Cobrança por mensagem entregue; franquia mensal de mensagens de serviço grátis.
"""

from __future__ import annotations

from dataclasses import dataclass, field

JANELA_S = 24 * 3600

TIPOS_ENTRADA = ("text", "audio", "image", "document", "button_reply")


@dataclass
class EventoWebhook:
    message_id: str
    numero: str
    timestamp: float
    tipo: str
    conteudo: str = ""
    duracao_s: float = 0.0  # áudio
    descricao: str = ""  # imagem ou documento
    intencao: str = ""  # marcada no caso de teste (a IA simulada lê isto)
    dificuldade: str = ""
    processo: int | None = None  # índice do processo do cliente ao qual a mensagem se refere
    conversa_id: int = -1

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS_ENTRADA:
            raise ValueError(f"tipo de mensagem inválido: {self.tipo}")


@dataclass
class Envio:
    numero: str
    timestamp: float
    categoria: str  # "servico", "template", "aviso_comum"
    tipo: str  # "texto", "interativo", "template"
    texto: str
    dentro_da_janela: bool
    preco_cheio: float  # quanto custaria sem franquia
    cobrado: float  # quanto foi de fato cobrado
    gratis_por_franquia: bool = False


class JanelaFechada(Exception):
    """Tentativa de mandar mensagem livre com a janela de 24 h fechada."""


@dataclass
class WhatsAppSimulado:
    preco_mensagem: float
    preco_template: float
    franquia: int
    template_dentro_da_janela_gratis: bool = True
    aplicar_franquia: bool = True
    ultima_do_cliente: dict = field(default_factory=dict)
    vistos: set = field(default_factory=set)
    envios: list = field(default_factory=list)
    franquia_usada: int = 0
    duplicatas_ignoradas: int = 0
    recebidas: int = 0

    # ------------------------------------------------------------------ entrada
    def receber(self, ev: EventoWebhook) -> bool:
        """Processa o webhook. Devolve ``False`` se for duplicata (ignorada)."""
        if ev.message_id in self.vistos:
            self.duplicatas_ignoradas += 1
            return False
        self.vistos.add(ev.message_id)
        self.recebidas += 1
        anterior = self.ultima_do_cliente.get(ev.numero, -1e18)
        self.ultima_do_cliente[ev.numero] = max(anterior, ev.timestamp)
        return True

    def janela_aberta(self, numero: str, t: float) -> bool:
        ultima = self.ultima_do_cliente.get(numero)
        return ultima is not None and t - ultima < JANELA_S

    # ------------------------------------------------------------------ saída
    def enviar(self, numero: str, t: float, texto: str, categoria: str = "servico", tipo: str = "texto") -> Envio:
        """Envia um balão. ``categoria``:

        - ``servico``: resposta livre; exige janela aberta; cobrada, com franquia;
        - ``template``: template de utilidade; grátis com a janela aberta, pago fora dela;
        - ``aviso_comum``: aviso proativo como mensagem comum, só com a janela aberta;
          cobrado como o template dentro da janela (grátis pela regra padrão).
        """
        aberta = self.janela_aberta(numero, t)
        gratis_franquia = False
        if categoria == "servico":
            if not aberta:
                raise JanelaFechada(f"janela fechada para {numero}; só template é permitido")
            preco = self.preco_mensagem
            if self.aplicar_franquia and self.franquia_usada < self.franquia:
                self.franquia_usada += 1
                cobrado = 0.0
                gratis_franquia = True
            else:
                cobrado = preco
        elif categoria == "template":
            tipo = "template"
            if aberta and self.template_dentro_da_janela_gratis:
                preco = 0.0
            else:
                preco = self.preco_template
            cobrado = preco
        elif categoria == "aviso_comum":
            if not aberta:
                raise JanelaFechada(f"janela fechada para {numero}; aviso precisa ser template")
            preco = 0.0 if self.template_dentro_da_janela_gratis else self.preco_template
            cobrado = preco
        else:
            raise ValueError(f"categoria desconhecida: {categoria}")
        envio = Envio(numero, t, categoria, tipo, texto, aberta, preco, cobrado, gratis_franquia)
        self.envios.append(envio)
        return envio
