# ===================[ SUPER SAPIENS – LOGIN / TOKEN ]===================
import os
import json
import base64
import time
import re
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple

import threading
import requests

# Selenium
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# ========================== CONFIG ==========================
COOKIES_DIR: str = os.getenv("SS_COOKIES_DIR", r"C:\Cookies-Selenium-SuperSapiens")
COOKIES_FILE: str = os.getenv("SS_COOKIES_FILE", "cookies.json")
TOKEN_FILE: str = os.getenv("SS_TOKEN_FILE", "token.json")
BACKEND_AUTH_REFRESH = "https://supersapiensbackend.agu.gov.br/auth/refresh_token"
BACKEND_PROFILE = "https://supersapiensbackend.agu.gov.br/profile"
MERCURE_URL = "https://supersapiensmercure.agu.gov.br/.well-known/mercure"

# Headless padrão (usado apenas quando já existe sessão/token; para login mostramos o automation)
HEADLESS_DEFAULT: bool = os.getenv("SS_HEADLESS", "0") in {"1", "true", "True"}

# Janela de segurança do token
SKEW_SECONDS: int = int(os.getenv("SS_TOKEN_SKEW", "200"))
MIN_TTL_SECONDS: int = int(os.getenv("SS_MIN_TTL_SECONDS", "0"))
TOKEN_DEBUG: bool = os.getenv("SS_TOKEN_DEBUG", "1") in {"1", "true", "True", "sim", "SIM"}

# URLs principais
SUPERSAPIENS_URL_HOME: str = "https://supersapiens.agu.gov.br/"
SUPERSAPIENS_URL_DIVIDA: str = "https://supersapiens.agu.gov.br/apps/divida"


# ================= REGISTRO DE NAVEGADORES DO SUPER SAPIENS =================
# Permite que a interface encerre somente os navegadores Selenium criados por
# este módulo quando o usuário solicita a parada de uma automação.
_NAVEGADORES_SUPER_SAPIENS = {}
_NAVEGADORES_SUPER_SAPIENS_LOCK = threading.Lock()


def registrar_navegador_super_sapiens(navegador):
    if navegador:
        try:
            with _NAVEGADORES_SUPER_SAPIENS_LOCK:
                _NAVEGADORES_SUPER_SAPIENS[id(navegador)] = navegador
        except Exception:
            pass
    return navegador


def desregistrar_navegador_super_sapiens(navegador) -> None:
    if navegador:
        try:
            with _NAVEGADORES_SUPER_SAPIENS_LOCK:
                _NAVEGADORES_SUPER_SAPIENS.pop(id(navegador), None)
        except Exception:
            pass


def encerrar_navegador_super_sapiens(navegador, log=None) -> None:
    if not navegador:
        return
    try:
        navegador.quit()
        if log:
            log("✅ Navegador do Super Sapiens encerrado.")
    except Exception:
        pass
    finally:
        desregistrar_navegador_super_sapiens(navegador)


def encerrar_navegadores_super_sapiens(log=None) -> int:
    """Encerra apenas navegadores Selenium registrados por este módulo."""
    try:
        with _NAVEGADORES_SUPER_SAPIENS_LOCK:
            navegadores = list(_NAVEGADORES_SUPER_SAPIENS.values())
            _NAVEGADORES_SUPER_SAPIENS.clear()
    except Exception:
        navegadores = []

    encerrados = 0
    for navegador in navegadores:
        try:
            navegador.quit()
            encerrados += 1
        except Exception:
            pass

    if encerrados and log:
        try:
            log(f"✅ {encerrados} navegador(es) do Super Sapiens encerrado(s).")
        except Exception:
            pass
    return encerrados


# ========================== JWT / TOKEN ==========================
def _parece_jwt(token: str) -> bool:
    """Verificação leve para formato de JWT assinado (3 segmentos)."""
    if not isinstance(token, str):
        return False
    token = token.strip()
    partes = token.split(".")
    return token.startswith("eyJ") and len(partes) == 3 and all(partes)


def _debug_token(mensagem: str) -> None:
    """Log de depuração sem expor o conteúdo do JWT."""
    if TOKEN_DEBUG:
        print(f"🔎 [TOKEN] {mensagem}")


def _diagnosticar_token(token: Optional[str], origem: str) -> bool:
    """Registra somente metadados seguros do token e informa se ele é válido."""
    if not token:
        _debug_token(f"{origem}: nenhum token localizado.")
        return False

    if not isinstance(token, str):
        _debug_token(f"{origem}: candidato com tipo inesperado: {type(token).__name__}.")
        return False

    token = token.strip()
    partes = token.split(".")
    payload = _jwt_payload(token) if len(partes) == 3 else None
    exp = payload.get("exp") if isinstance(payload, dict) else None
    iat = payload.get("iat") if isinstance(payload, dict) else None

    ttl = None
    if isinstance(exp, (int, float)):
        ttl = int(exp - datetime.now(tz=timezone.utc).timestamp())

    formato = _parece_jwt(token)
    valido = token_valido(token) if formato else False
    _debug_token(
        f"{origem}: candidato encontrado | tamanho={len(token)} | segmentos={len(partes)} | "
        f"formato_jwt={formato} | payload_ok={isinstance(payload, dict)} | "
        f"iat={iat} | exp={exp} | ttl_s={ttl} | valido={valido}."
    )
    return valido


def _b64url_decode(data: str) -> bytes:
    """Decodifica base64 URL-safe, ajustando padding."""
    rem = len(data) % 4
    if rem:
        data += "=" * (4 - rem)
    return base64.urlsafe_b64decode(data.encode("utf-8"))


def _jwt_payload(token: str) -> Optional[dict]:
    """Retorna o payload do JWT (ou None em falha)."""
    try:
        payload_b64 = token.split(".")[1]
        decoded = _b64url_decode(payload_b64)
        return json.loads(decoded.decode("utf-8"))
    except Exception:
        return None


def _jwt_exp_and_iat(token: str) -> Tuple[Optional[int], Optional[int]]:
    """Extrai exp/iat do JWT (epoch segundos)."""
    payload = _jwt_payload(token)
    if not payload:
        return None, None
    return payload.get("exp"), payload.get("iat")


def token_valido(token: Optional[str], skew_seconds: int = SKEW_SECONDS, min_ttl: int = MIN_TTL_SECONDS) -> bool:
    """
    Considera válido se:
      • é um JWT, possui 'exp'
      • faltam mais do que max(skew_seconds, min_ttl) segundos para expirar
    """
    if not token or not _parece_jwt(token):
        return False
    exp, _ = _jwt_exp_and_iat(token)
    if not exp:
        return False
    agora = int(datetime.now(tz=timezone.utc).timestamp())
    ttl = exp - agora
    return ttl > max(skew_seconds, min_ttl)


# ======================= TOKEN EM ARQUIVO =======================
def _token_path() -> str:
    """Caminho do arquivo de token persistido."""
    os.makedirs(COOKIES_DIR, exist_ok=True)
    return os.path.join(COOKIES_DIR, TOKEN_FILE)


def salvar_token_em_arquivo(token: str) -> None:
    """Salva o token e os metadados de forma atômica em token.json."""
    if not _parece_jwt(token):
        _debug_token("salvar_token_em_arquivo: o valor recebido não possui formato JWT; gravação cancelada.")
        return

    exp, iat = _jwt_exp_and_iat(token)
    data = {
        "token": token,
        "exp": exp,
        "iat": iat,
        "payload": _jwt_payload(token) or {},
        "salvo_em": datetime.now(tz=timezone.utc).isoformat(),
    }

    caminho = _token_path()
    temporario = caminho + ".tmp"
    _debug_token(f"Persistindo token em: {caminho}")
    try:
        with open(temporario, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(temporario, caminho)
    except Exception as ex:
        _debug_token(f"Falha física ao gravar token.json: {type(ex).__name__}: {ex}")
        raise

    # Confirma imediatamente que o arquivo pode ser lido e contém o mesmo JWT.
    token_lido = carregar_token_bruto_de_arquivo()
    if token_lido != token:
        raise RuntimeError(
            f"JWT foi capturado, mas a persistência em {caminho} não pôde ser confirmada."
        )
    _debug_token(f"token.json salvo e relido com sucesso. exp={exp} | iat={iat}.")


def carregar_token_bruto_de_arquivo() -> Optional[str]:
    """
    Carrega o JWT persistido sem rejeitá-lo pela janela de segurança.

    Essa leitura é usada somente pelo endpoint de refresh, pois um token que
    esteja próximo da expiração ainda pode ser aceito por /auth/refresh_token.
    """
    path = _token_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        token = data.get("token")
        return token if token and _parece_jwt(token) else None
    except Exception:
        return None


def carregar_token_de_arquivo() -> Optional[str]:
    """Carrega o token de token.json, retornando apenas JWT ainda válido."""
    token = carregar_token_bruto_de_arquivo()
    return token if token and token_valido(token) else None



# ======================== COOKIES (SELENIUM) =======================
def store_cookies(navegador, directory: str = COOKIES_DIR, filename: str = COOKIES_FILE) -> None:
    """Persiste cookies do automation para agilizar próximas execuções."""
    os.makedirs(directory, exist_ok=True)
    caminho = os.path.join(directory, filename)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(navegador.get_cookies(), f, ensure_ascii=False, indent=2)
    print(f"🍪 Cookies salvos em: {caminho}")


def load_cookies(navegador, directory: str = COOKIES_DIR, filename: str = COOKIES_FILE) -> List[dict]:
    """Carrega cookies (se existirem) e injeta no automation."""
    caminho = os.path.join(directory, filename)
    if not os.path.exists(caminho):
        print("ℹ️  Arquivo de cookies não encontrado (login pode ser necessário).")
        return []
    with open(caminho, "r", encoding="utf-8") as f:
        cookies = json.load(f)

    try:
        navegador.get(SUPERSAPIENS_URL_HOME)
    except Exception:
        pass

    ok = 0
    for cookie in cookies:
        clean = {k: v for k, v in cookie.items() if k in {"name", "value", "domain", "path", "expiry", "secure"}}
        try:
            navegador.add_cookie(clean)
            ok += 1
        except Exception:
            continue
    print(f"✅ Cookies carregados ({ok}/{len(cookies)}).")
    return cookies


# ======================= EXTRAÇÃO DO JWT (WEB) =======================
def _url_super_sapiens(url: str) -> bool:
    """Retorna True quando a página atual pertence ao frontend do Super Sapiens."""
    try:
        url = str(url or "").strip().lower()
        return url.startswith("https://supersapiens.agu.gov.br")
    except Exception:
        return False


def extrair_token_local_storage(navegador) -> Optional[str]:
    """
    Fonte prioritária de JWT no frontend atual do Super Sapiens.

    O frontend mantém atualmente as chaves ``token``, ``exp`` e ``timestamp``
    no localStorage da origem https://supersapiens.agu.gov.br. A leitura é feita
    diretamente nessa chave para evitar depender da varredura genérica de todo
    o storage.
    """
    try:
        url_atual = navegador.current_url or ""
    except Exception as ex:
        _debug_token(
            "localStorage['token']: não foi possível identificar a URL atual: "
            f"{type(ex).__name__}: {ex}"
        )
        return None

    if not _url_super_sapiens(url_atual):
        _debug_token(
            "localStorage['token']: origem ainda não é o Super Sapiens | "
            f"URL={url_atual}"
        )
        return None

    try:
        dados = navegador.execute_script(
            """
            return {
                token: window.localStorage.getItem('token'),
                exp: window.localStorage.getItem('exp'),
                timestamp: window.localStorage.getItem('timestamp'),
                version: window.localStorage.getItem('version'),
                loginType: window.localStorage.getItem('loginType')
            };
            """
        ) or {}
    except Exception as ex:
        _debug_token(
            "localStorage['token']: erro de leitura | "
            f"{type(ex).__name__}: {ex}"
        )
        return None

    token = dados.get("token")
    exp_storage = dados.get("exp")
    timestamp_storage = dados.get("timestamp")
    versao = dados.get("version")
    login_type = dados.get("loginType")

    _debug_token(
        "localStorage direto | "
        f"token_presente={bool(token)} | exp_storage={exp_storage} | "
        f"timestamp_storage={timestamp_storage} | version={versao} | "
        f"loginType={login_type}"
    )

    if not token:
        return None

    candidato = _normalizar_candidato_token(str(token))
    if not candidato:
        # O valor pode eventualmente vir serializado dentro de uma string JSON.
        candidato = _extrair_jwt_de_texto(str(token))

    if candidato:
        _diagnosticar_token(candidato, "localStorage['token']")
        return candidato

    _debug_token(
        "localStorage['token']: valor encontrado, mas não possui formato JWT válido."
    )
    return None


def aguardar_token_local_storage(
    navegador,
    timeout: float = 30.0,
    intervalo: float = 1.0,
) -> Optional[str]:
    """
    Aguarda o navegador retornar à origem do Super Sapiens e a chave
    localStorage['token'] receber um JWT válido.

    Isso evita a condição de corrida em que o login GOV.BR já terminou
    visualmente, mas o Angular ainda não persistiu o token.
    """
    inicio = time.monotonic()
    ultima_url = None
    tentativa = 0

    while (time.monotonic() - inicio) < max(float(timeout), 0.1):
        tentativa += 1
        try:
            url_atual = navegador.current_url or ""
        except Exception:
            url_atual = ""

        if url_atual != ultima_url:
            _debug_token(
                f"Aguardando JWT no localStorage | tentativa={tentativa} | URL={url_atual}"
            )
            ultima_url = url_atual

        if _url_super_sapiens(url_atual):
            token = extrair_token_local_storage(navegador)
            if token and token_valido(token):
                _debug_token(
                    "JWT válido localizado diretamente em localStorage['token']."
                )
                return token

            if token:
                _debug_token(
                    "localStorage['token'] já existe, mas ainda não passou na validação."
                )

        time.sleep(max(float(intervalo), 0.1))

    _debug_token(
        f"Timeout de {timeout}s aguardando JWT válido em localStorage['token']."
    )
    return None

def _normalizar_candidato_token(valor) -> Optional[str]:
    if not isinstance(valor, str):
        return None
    candidato = valor.strip().strip('"').strip("'").strip()
    if candidato.lower().startswith("bearer "):
        candidato = candidato.split(" ", 1)[1].strip()
    return candidato if _parece_jwt(candidato) else None


def _extrair_jwt_de_objeto(obj, profundidade: int = 0) -> Optional[str]:
    """Busca recursivamente JWT em JSON/listas, inclusive em estruturas aninhadas."""
    if profundidade > 8:
        return None

    if isinstance(obj, str):
        direto = _normalizar_candidato_token(obj)
        if direto:
            return direto
        return _extrair_jwt_de_texto(obj, tentar_json=False)

    if isinstance(obj, dict):
        chaves_prioritarias = (
            "access_token", "accessToken", "token", "jwt", "id_token", "idToken",
            "Authorization", "authorization", "auth._token.local", "auth.token",
        )
        for chave in chaves_prioritarias:
            if chave in obj:
                token = _extrair_jwt_de_objeto(obj.get(chave), profundidade + 1)
                if token:
                    return token
        for valor in obj.values():
            token = _extrair_jwt_de_objeto(valor, profundidade + 1)
            if token:
                return token

    if isinstance(obj, (list, tuple)):
        for valor in obj:
            token = _extrair_jwt_de_objeto(valor, profundidade + 1)
            if token:
                return token

    return None


def _extrair_jwt_de_texto(texto: str, tentar_json: bool = True) -> Optional[str]:
    """
    Localiza JWT em texto bruto de forma tolerante a:
      - prefixo Bearer;
      - JSON com espaços;
      - JSON aninhado;
      - JWT embutido em strings maiores.
    """
    if not isinstance(texto, str):
        return None

    texto = texto.strip()
    direto = _normalizar_candidato_token(texto)
    if direto:
        return direto

    if tentar_json and texto and texto[0] in "{[\"":
        try:
            obj = json.loads(texto)
            token = _extrair_jwt_de_objeto(obj)
            if token:
                return token
        except Exception:
            pass

    # Captura genérica: JWT assinado costuma possuir três segmentos base64url.
    match = re.search(r"(?:Bearer\s+)?(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", texto, flags=re.I)
    if match:
        candidato = match.group(1).strip()
        if _parece_jwt(candidato):
            return candidato

    # Chaves conhecidas, aceitando espaços ao redor de ':' e valores Bearer.
    chaves = (
        "access_token", "accessToken", "token", "jwt", "id_token", "idToken",
        "Authorization", "authorization", "auth._token.local", "auth.token",
    )
    for chave in chaves:
        padrao = rf'["\']{re.escape(chave)}["\']\s*:\s*["\'](?:Bearer\s+)?(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)'
        match = re.search(padrao, texto, flags=re.I)
        if match and _parece_jwt(match.group(1)):
            return match.group(1)

    return None


def _extrair_jwt_dos_logs_rede(navegador) -> Optional[str]:
    """Procura Authorization: Bearer <JWT> nos eventos de rede do Chrome."""
    try:
        entradas = navegador.get_log("performance")
    except Exception as ex:
        _debug_token(f"Logs de rede indisponíveis: {type(ex).__name__}: {ex}")
        return None

    _debug_token(f"Analisando {len(entradas)} evento(s) de rede do Chrome.")
    for entrada in reversed(entradas):
        try:
            envelope = json.loads(entrada.get("message", "{}"))
            mensagem = envelope.get("message", {})
            metodo = mensagem.get("method")
            params = mensagem.get("params", {})

            headers = {}
            if metodo == "Network.requestWillBeSent":
                headers = (params.get("request") or {}).get("headers") or {}
            elif metodo in {"Network.requestWillBeSentExtraInfo", "Network.responseReceivedExtraInfo"}:
                headers = params.get("headers") or {}
            else:
                continue

            for nome, valor in headers.items():
                if str(nome).lower() == "authorization":
                    token = _extrair_jwt_de_texto(str(valor))
                    if token:
                        _debug_token("JWT localizado no header Authorization de uma requisição do navegador.")
                        return token
        except Exception:
            continue
    return None


def _diagnosticar_estado_navegador(navegador) -> None:
    if not TOKEN_DEBUG:
        return
    try:
        url = navegador.current_url or ""
    except Exception as ex:
        url = f"<erro: {ex}>"

    try:
        cookies = navegador.get_cookies() or []
        nomes_cookies = sorted({str(c.get("name", "")) for c in cookies if c.get("name")})
    except Exception:
        nomes_cookies = []

    try:
        info = navegador.execute_script("""
            return {
              localKeys: Object.keys(localStorage || {}),
              sessionKeys: Object.keys(sessionStorage || {}),
              readyState: document.readyState,
              title: document.title
            };
        """) or {}
    except Exception as ex:
        info = {"erro_storage": str(ex)}

    _debug_token(f"URL atual: {url}")
    _debug_token(f"Cookies presentes ({len(nomes_cookies)}): {nomes_cookies}")
    _debug_token(f"Storage/DOM: {info}")


def extrair_bearer_do_navegador(navegador, cookies: List[dict]) -> Optional[str]:
    """
    Captura o JWT na seguinte ordem:
      1) localStorage["token"] diretamente (fonte principal atual);
      2) cookies;
      3) varredura de localStorage/sessionStorage;
      4) variáveis globais conhecidas;
      5) headers Authorization observados na rede do Chrome.
    """
    # 1) Fonte principal observada no frontend atual do Super Sapiens.
    candidato_direto = extrair_token_local_storage(navegador)
    if candidato_direto:
        return candidato_direto

    suspeitos = {
        "Authorization", "authorization", "token", "access_token", "accessToken", "id_token",
        "idToken", "ssoGovBr", "SSOGOVBR", "supersapiens_token", "auth._token.local", "auth.token",
    }

    # 2) cookies
    for c in cookies or []:
        valor = c.get("value", "")
        nome = c.get("name", "")
        if nome in suspeitos:
            candidato = _extrair_jwt_de_texto(str(valor))
            if candidato:
                _debug_token(f"JWT localizado no cookie '{nome}'.")
                return candidato
        candidato = _extrair_jwt_de_texto(str(valor))
        if candidato:
            _debug_token(f"JWT localizado em cookie não padronizado '{nome}'.")
            return candidato

    # 3/4) local/sessionStorage + globais
    try:
        store = navegador.execute_script("""
          const out = { localStorage:{}, sessionStorage:{}, globals:{} };
          for (let i=0;i<localStorage.length;i++){ const k=localStorage.key(i); out.localStorage[k]=localStorage.getItem(k); }
          for (let i=0;i<sessionStorage.length;i++){ const k=sessionStorage.key(i); out.sessionStorage[k]=sessionStorage.getItem(k); }
          out.globals.__env = (window.__env ? window.__env : null);
          out.globals.__APP_STATE = (window.__APP_STATE ? window.__APP_STATE : null);
          return out;
        """) or {"localStorage": {}, "sessionStorage": {}, "globals": {}}
    except Exception as ex:
        _debug_token(f"Falha ao ler storages do navegador: {type(ex).__name__}: {ex}")
        store = {"localStorage": {}, "sessionStorage": {}, "globals": {}}

    for origem in ("localStorage", "sessionStorage"):
        dct = store.get(origem) or {}
        _debug_token(f"{origem}: chaves encontradas={list(dct.keys())}")
        for chave, valor in dct.items():
            candidato = _extrair_jwt_de_objeto(valor)
            if candidato:
                _debug_token(f"JWT localizado em {origem}['{chave}'].")
                return candidato

    for chave, valor in (store.get("globals") or {}).items():
        candidato = _extrair_jwt_de_objeto(valor)
        if candidato:
            _debug_token(f"JWT localizado em window.{chave}.")
            return candidato

    # 5) rede - fallback quando o SPA mantém o token apenas em memória.
    candidato = _extrair_jwt_dos_logs_rede(navegador)
    if candidato:
        return candidato

    _debug_token("Nenhum JWT localizado em cookies, storages, globais ou logs de rede.")
    return None


# ====================== NAVEGAÇÃO / LOGIN ======================
def option_navegador(headless: bool = HEADLESS_DEFAULT):
    """Opções padrão do Chrome (diminui fingerprints)"""
    options = webdriver.ChromeOptions()
    options.add_argument("enable-automation")
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-extensions")
    options.add_argument("--dns-prefetch-disable")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-infobars")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--use_subprocess")
    # Necessário para diagnosticar/capturar Authorization: Bearer das requests do SPA.
    try:
        options.set_capability("goog:loggingPrefs", {"performance": "ALL", "browser": "ALL"})
    except Exception:
        pass
    return options


def acessa_home(navegador) -> None:
    navegador.get(SUPERSAPIENS_URL_HOME)
    time.sleep(1)


def acessa_divida(navegador) -> None:
    navegador.get(SUPERSAPIENS_URL_DIVIDA)
    time.sleep(1)


def login(navegador) -> int:
    """
    ⚠️ Estrutura mantida conforme solicitado.
    Fluxo: clicar em 'Entrar com gov.br' → abrir QR Code → aguardar área logada.
    Retorna 0 em sucesso, 1 em falha.
    """
    path_btn_entrar_gov = '//*[@id="login"]/cdk-login-v2-form/div/div/div[2]/button'
    qr_code_path        = '//*[@id="login-cpf"]/div[5]/a'
    logado              = '//*[@id="container-3"]/content/painel/div[1]/div/div[1]/div[1]/span'

    alternativos_btn = [
        path_btn_entrar_gov,
        "//button[contains(., 'Entrar com gov.br')]",
        "//button[contains(@class, 'govbr')]",
        "//button[contains(translate(., 'ENTRAR', 'entrar'), 'entrar')]",
    ]
    alternativos_qr = [
        qr_code_path,
        "//a[contains(., 'QR Code') or contains(., 'QRcode') or contains(., 'QR')]",
        "//a[contains(@href, 'qrcode')]",
    ]

    try:
        navegador.get("https://supersapiens.agu.gov.br/auth/login?returnUrl=%2Fapps%2Fdivida")
        WebDriverWait(navegador, 10).until(EC.presence_of_element_located((By.TAG_NAME, "body")))

        # botão "Entrar com gov.br"
        clicked = False
        for xp in alternativos_btn:
            try:
                WebDriverWait(navegador, 30).until(EC.element_to_be_clickable((By.XPATH, xp))).click()
                clicked = True
                break
            except Exception:
                continue
        if not clicked:
            print("⚠️  Não localizei o botão 'Entrar com gov.br' (tentativas esgotadas).")
            return 1

        # link "QR Code"
        qr_ok = False
        for xp in alternativos_qr:
            try:
                WebDriverWait(navegador, 30).until(EC.element_to_be_clickable((By.XPATH, xp))).click()
                qr_ok = True
                break
            except Exception:
                continue
        if not qr_ok:
            print("⚠️  Não localizei o link 'QR Code'. Escaneie o QR se aparecer automaticamente.")

        # aguarda a área logada (ou mudança para /apps/*)
        try:
            WebDriverWait(navegador, 120).until(
                EC.any_of(
                    EC.presence_of_element_located((By.XPATH, logado)),
                    EC.url_contains("/apps/")
                )
            )
        except Exception:
            pass

        return 0
    except Exception:
        return 1


def _force_login_and_extract(navegador) -> Optional[str]:
    """
    Dispara o login GOV.BR e aguarda explicitamente o JWT novo no localStorage.

    Ordem pós-login:
      1) aguarda retorno à origem supersapiens.agu.gov.br;
      2) acessa /apps/divida para estabilizar a SPA;
      3) aguarda localStorage['token'] por até 30 s;
      4) somente então usa cookies/storage genérico/rede como fallback;
      5) salva cookies para reutilização futura.
    """
    print("🔐 Iniciando login GOV.BR (QR)…")
    ok = login(navegador)
    if ok != 0:
        print(
            "⚠️  login() não confirmou a área logada. "
            "Prosseguindo com a espera do retorno ao Super Sapiens…"
        )

    try:
        url_atual = navegador.current_url or ""
    except Exception:
        url_atual = ""
    _debug_token(f"URL imediatamente após login(): {url_atual}")

    # A navegação explícita força a execução dentro da origem correta do storage.
    try:
        acessa_divida(navegador)
    except Exception as ex:
        _debug_token(
            "Falha ao acessar /apps/divida após login: "
            f"{type(ex).__name__}: {ex}"
        )

    token = aguardar_token_local_storage(
        navegador,
        timeout=30,
        intervalo=1,
    )

    # Se o token ainda não apareceu, atualiza a SPA uma única vez e repete.
    if not token:
        try:
            if _url_super_sapiens(navegador.current_url or ""):
                _debug_token(
                    "JWT não apareceu na primeira espera; atualizando /apps/divida uma vez."
                )
                navegador.refresh()
                token = aguardar_token_local_storage(
                    navegador,
                    timeout=15,
                    intervalo=1,
                )
        except Exception as ex:
            _debug_token(
                "Falha ao atualizar a SPA durante captura: "
                f"{type(ex).__name__}: {ex}"
            )

    # Fallback compatível com versões futuras/anteriores do frontend.
    if not token:
        try:
            cookies_atual = navegador.get_cookies()
        except Exception:
            cookies_atual = []

        token = extrair_bearer_do_navegador(
            navegador,
            cookies_atual,
        )
        if token:
            _diagnosticar_token(token, "fallback pós-login")

    try:
        store_cookies(navegador)
    except Exception as ex:
        _debug_token(f"Falha ao salvar cookies: {type(ex).__name__}: {ex}")

    if not token:
        _diagnosticar_estado_navegador(navegador)

    return token


# ======================= OBTENÇÃO DO TOKEN =======================
def obter_token(forcar_novo: bool = False) -> str:
    """
    Obtém um JWT válido do Super Sapiens.

    Estratégia atual:
      1) reutiliza token.json quando válido;
      2) tenta recuperar a sessão já autenticada no Chrome;
      3) prioriza localStorage['token'];
      4) se necessário, executa login GOV.BR e aguarda o novo JWT;
      5) persiste atomically em token.json e confirma a releitura antes de fechar.
    """
    _debug_token(
        f"Iniciando obter_token(forcar_novo={forcar_novo}) | "
        f"diretorio={COOKIES_DIR} | token_file={TOKEN_FILE} | skew={SKEW_SECONDS}s."
    )

    # =========================================================
    # 1. TOKEN PERSISTIDO
    # =========================================================
    token_bruto = None if forcar_novo else carregar_token_bruto_de_arquivo()

    if token_bruto:
        if _diagnosticar_token(token_bruto, "token.json") and token_valido(token_bruto):
            _debug_token("Token válido reaproveitado de token.json.")
            return token_bruto

        _debug_token(
            "token.json existe, mas o JWT está inválido/expirado; "
            "seguindo para recuperação pelo navegador."
        )
    else:
        caminho = _token_path()
        if os.path.exists(caminho):
            _debug_token(
                "token.json existe, porém o campo token não contém um JWT completo válido."
            )
        else:
            _debug_token("token.json ainda não existe.")

    # =========================================================
    # 2. NAVEGADOR
    # =========================================================
    headless = HEADLESS_DEFAULT
    if headless:
        print("ℹ️  Ativando automation visível para facilitar login.")
        headless = False

    navegador = registrar_navegador_super_sapiens(
        webdriver.Chrome(options=option_navegador(headless))
    )

    try:
        try:
            navegador.execute_cdp_cmd("Network.enable", {})
            _debug_token("CDP Network habilitado para fallback de Authorization.")
        except Exception as ex:
            _debug_token(
                "Não foi possível habilitar CDP Network: "
                f"{type(ex).__name__}: {ex}"
            )

        # =====================================================
        # 3. REAPROVEITAMENTO DA SESSÃO DO CHROME
        # =====================================================
        acessa_home(navegador)

        try:
            load_cookies(navegador)
        except Exception as ex:
            _debug_token(
                f"Falha ao carregar cookies persistidos: {type(ex).__name__}: {ex}"
            )

        try:
            acessa_divida(navegador)
        except Exception as ex:
            _debug_token(
                f"Falha ao acessar /apps/divida: {type(ex).__name__}: {ex}"
            )

        # Primeiro tenta a fonte determinística diretamente.
        token = aguardar_token_local_storage(
            navegador,
            timeout=8,
            intervalo=0.5,
        )

        # Fallback genérico para sessão antiga/estrutura diferente.
        if not token:
            try:
                cookies_atuais = navegador.get_cookies()
            except Exception:
                cookies_atuais = []

            token = extrair_bearer_do_navegador(
                navegador,
                cookies_atuais,
            )
            _diagnosticar_token(token, "captura antes do login forçado")

        try:
            url_atual = navegador.current_url or ""
        except Exception:
            url_atual = ""
        _debug_token(f"URL após tentativa de reaproveitamento: {url_atual}")

        # =====================================================
        # 4. LOGIN NOVO, SE NECESSÁRIO
        # =====================================================
        if (
            not token
            or not token_valido(token)
            or "/auth/login" in url_atual
            or not _url_super_sapiens(url_atual)
        ):
            token = _force_login_and_extract(navegador)

        # =====================================================
        # 5. VALIDAÇÃO DO JWT CAPTURADO
        # =====================================================
        if not token:
            _diagnosticar_estado_navegador(navegador)
            raise RuntimeError(
                "Login concluído, porém nenhum JWT foi localizado. "
                "A chave localStorage['token'] não apresentou um JWT válido e "
                "os fallbacks de cookies/storage/rede também falharam. "
                "Consulte as linhas 🔎 [TOKEN] anteriores."
            )

        if not _diagnosticar_token(token, "token final capturado") or not token_valido(token):
            _diagnosticar_estado_navegador(navegador)
            raise RuntimeError(
                "Um valor de token foi capturado, porém ele não é um JWT válido "
                "ou já está dentro da janela de expiração. "
                "Consulte exp/iat/ttl nas linhas 🔎 [TOKEN]."
            )

        # =====================================================
        # 6. PERSISTÊNCIA E RELEITURA
        # =====================================================
        salvar_token_em_arquivo(token)

        token_confirmado = carregar_token_bruto_de_arquivo()
        if not token_confirmado:
            raise RuntimeError(
                f"JWT válido foi capturado, mas token.json não pôde ser relido em {_token_path()}."
            )

        if token_confirmado != token:
            raise RuntimeError(
                "JWT válido foi capturado e houve gravação de token.json, "
                "mas o valor relido é diferente do token capturado."
            )

        if not token_valido(token_confirmado):
            raise RuntimeError(
                "token.json foi gravado e relido, porém o JWT persistido não passou "
                "na validação final de expiração."
            )

        _debug_token(
            "Fluxo concluído: localStorage/navegador -> JWT válido -> "
            "token.json gravado -> token.json relido com sucesso."
        )
        return token_confirmado

    finally:
        encerrar_navegador_super_sapiens(navegador)


# ======================= REFRESH / KEEP-ALIVE =======================
LogFn = Optional[Callable[[str], None]]
_REFRESH_LOCK = threading.Lock()


def _log_token(log: LogFn, mensagem: str) -> None:
    """Envia a mensagem para a interface ou para o console."""
    if log:
        try:
            log(mensagem)
            return
        except Exception:
            pass
    print(mensagem)


def renovar_token_agora(
    token_atual: Optional[str] = None,
    log: LogFn = None,
    fallback_login: bool = False,
) -> Optional[str]:
    """
    Renova o JWT exclusivamente pelo endpoint /auth/refresh_token.

    IMPORTANTE:
    - esta função nunca abre Selenium;
    - nunca chama obter_token();
    - o parâmetro fallback_login é mantido apenas por compatibilidade com
      chamadas antigas, mas é deliberadamente ignorado;
    - o novo token é salvo em token.json e será usado nas requests seguintes.
    """
    del fallback_login  # compatibilidade sem permitir abertura do navegador

    # Para refresh, usamos também o token bruto, ainda que esteja dentro da
    # janela de segurança de expiração configurada em SKEW_SECONDS.
    token_base = carregar_token_bruto_de_arquivo() or token_atual
    if not token_base or not _parece_jwt(token_base):
        _log_token(log, "⚠️ Não há token persistido disponível para renovação automática.")
        return None

    with _REFRESH_LOCK:
        # Outra thread pode ter renovado enquanto esta aguardava o lock.
        token_mais_recente = carregar_token_bruto_de_arquivo()
        if (
            token_mais_recente
            and token_mais_recente != token_base
            and token_valido(token_mais_recente, skew_seconds=0)
        ):
            return token_mais_recente

        headers = {
            "Accept": "application/json, text/plain, */*",
            "Authorization": f"Bearer {token_base}",
            "Origin": "https://supersapiens.agu.gov.br",
            "Referer": "https://supersapiens.agu.gov.br/",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            ),
        }

        try:
            resposta = requests.get(
                BACKEND_AUTH_REFRESH,
                headers=headers,
                timeout=60,
            )
        except Exception as ex:
            _log_token(log, f"⚠️ Falha de conexão ao renovar o token: {ex}")
            return None

        if resposta.status_code != 200:
            _log_token(
                log,
                f"⚠️ O refresh automático retornou HTTP {resposta.status_code}. "
                "A varredura continuará tentando o refresh sem abrir o navegador.",
            )
            return None

        try:
            dados = resposta.json() if resposta.content else {}
        except Exception:
            dados = {}

        if isinstance(dados, str):
            novo_token = dados
        elif isinstance(dados, dict):
            novo_token = (
                dados.get("token")
                or dados.get("access_token")
                or dados.get("jwt")
            )
        else:
            novo_token = None

        if not novo_token or not _parece_jwt(novo_token):
            _log_token(log, "⚠️ O endpoint de refresh não retornou um JWT válido.")
            return None

        salvar_token_em_arquivo(novo_token)
        _log_token(
            log,
            "🔁 Token do Super Sapiens renovado e salvo às "
            f"{datetime.now().strftime('%H:%M:%S')}.",
        )
        return novo_token


def obter_token_para_request(
    token_atual: Optional[str] = None,
    forcar_refresh: bool = False,
    fallback_login: bool = False,
    log: LogFn = None,
) -> Optional[str]:
    """Retorna o token mais recente sem abrir navegador durante requests longas."""
    del fallback_login  # compatibilidade; refresh nunca deve abrir login

    token_arquivo = carregar_token_de_arquivo()
    if not forcar_refresh:
        if token_arquivo:
            return token_arquivo
        if token_atual and token_valido(token_atual):
            return token_atual

    return renovar_token_agora(
        token_atual=carregar_token_bruto_de_arquivo() or token_atual,
        log=log,
        fallback_login=False,
    )


def _obter_jwt_interno(token_principal: str, log: LogFn = None) -> Optional[str]:
    """Obtém o JWT usado pelo Mercure, quando disponibilizado pelo perfil."""
    try:
        resposta = requests.get(
            BACKEND_PROFILE,
            headers={
                "Accept": "application/json, text/plain, */*",
                "Authorization": f"Bearer {token_principal}",
                "Origin": "https://supersapiens.agu.gov.br",
                "Referer": "https://supersapiens.agu.gov.br/",
            },
            timeout=30,
        )
        if resposta.status_code == 200:
            perfil = resposta.json()
            nome = perfil.get("nome", "N/D")
            _log_token(log, f"👤 Perfil validado para refresh: {nome}.")
            return perfil.get("jwt")
    except Exception:
        pass
    return None


def refresh_token_periodicamente(
    intervalo_refresh_min: int = 45,
    intervalo_ping_min: int = 5,
    log: LogFn = None,
):
    """
    Mantém a sessão ativa sem Selenium.

    Renova o token principal em /auth/refresh_token, salva o novo JWT em
    token.json, atualiza o JWT interno por /profile e executa o keep-alive do
    Mercure. A primeira renovação ocorre imediatamente.
    """
    stop_event = threading.Event()

    def _job():
        jwt_interno = None
        ultimo_refresh = 0.0

        while not stop_event.is_set():
            agora = time.time()
            try:
                if agora - ultimo_refresh >= max(1, intervalo_refresh_min) * 60:
                    token_base = carregar_token_bruto_de_arquivo()
                    novo_token = renovar_token_agora(
                        token_atual=token_base,
                        log=log,
                        fallback_login=False,
                    )
                    if novo_token:
                        ultimo_refresh = time.time()
                        jwt_interno = _obter_jwt_interno(novo_token, log=log)
                    else:
                        _log_token(
                            log,
                            "⚠️ O refresh periódico não obteve um novo token. "
                            "A próxima tentativa ocorrerá automaticamente, sem abrir login.",
                        )

                if jwt_interno:
                    token_principal = carregar_token_bruto_de_arquivo()
                    payload = _jwt_payload(token_principal or "") or {}
                    username = str(payload.get("username") or "").strip()
                    topicos = (
                        [username, f"{username}/chat", f"/assinador/{username}"]
                        if username
                        else []
                    )
                    if topicos:
                        try:
                            requests.get(
                                MERCURE_URL,
                                headers={
                                    "Accept": "text/event-stream",
                                    "Authorization": f"Bearer {jwt_interno}",
                                    "Origin": "https://supersapiens.agu.gov.br",
                                    "Referer": "https://supersapiens.agu.gov.br/",
                                },
                                params={"topic": topicos},
                                timeout=3,
                            )
                        except requests.exceptions.ReadTimeout:
                            pass
                        except Exception:
                            pass

            except Exception as ex:
                _log_token(log, f"⚠️ Erro no ciclo de refresh do token: {ex}")

            stop_event.wait(max(1, intervalo_ping_min) * 60)

    thread = threading.Thread(
        target=_job,
        daemon=True,
        name="SuperSapiensTokenRefresh",
    )
    thread.start()
    _log_token(
        log,
        "🕒 Refresh automático iniciado sem Selenium "
        f"(token a cada {intervalo_refresh_min} min).",
    )
    return {"thread": thread, "stop_event": stop_event}


def parar_refresh_token_periodico(controle) -> None:
    """Encerra a thread criada por refresh_token_periodicamente."""
    if not controle:
        return
    stop_event = controle.get("stop_event") if isinstance(controle, dict) else controle
    if hasattr(stop_event, "set"):
        stop_event.set()
    if isinstance(controle, dict):
        thread = controle.get("thread")
        if thread and hasattr(thread, "join") and thread.is_alive():
            thread.join(timeout=2)


# ===================[ FIM – LOGIN / TOKEN ]===================
