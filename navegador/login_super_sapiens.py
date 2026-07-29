# ===================[ SUPER SAPIENS – LOGIN / TOKEN ]===================
import os
import json
import base64
import time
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
    """Verificação leve para formato de JWT."""
    return isinstance(token, str) and token.startswith("eyJ") and len(token.split(".")) == 3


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
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:
            pass
    os.replace(temporario, caminho)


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
def store_cookies(
    navegador,
    directory: str = COOKIES_DIR,
    filename: str = COOKIES_FILE,
) -> None:
    """
    Salva cookies de forma atômica para evitar arquivos vazios
    ou parcialmente gravados.
    """
    os.makedirs(directory, exist_ok=True)

    caminho = os.path.join(directory, filename)
    caminho_temporario = caminho + ".tmp"

    cookies = navegador.get_cookies()

    with open(
        caminho_temporario,
        "w",
        encoding="utf-8",
    ) as arquivo:
        json.dump(
            cookies,
            arquivo,
            ensure_ascii=False,
            indent=2,
        )
        arquivo.flush()

        try:
            os.fsync(arquivo.fileno())
        except Exception:
            pass

    os.replace(caminho_temporario, caminho)

    print(f"🍪 Cookies salvos em: {caminho}")


def load_cookies(
    navegador,
    directory: str = COOKIES_DIR,
    filename: str = COOKIES_FILE,
) -> List[dict]:
    """
    Carrega cookies persistidos e os injeta no navegador.

    Arquivos vazios ou corrompidos são renomeados para diagnóstico,
    permitindo que o login continue normalmente.
    """
    caminho = os.path.join(directory, filename)

    if not os.path.exists(caminho):
        print("ℹ️ Arquivo de cookies não encontrado. Login pode ser necessário.")
        return []

    try:
        if os.path.getsize(caminho) == 0:
            raise ValueError("O arquivo de cookies está vazio.")

        with open(caminho, "r", encoding="utf-8-sig") as arquivo:
            cookies = json.load(arquivo)

        if not isinstance(cookies, list):
            raise ValueError(
                "Estrutura inválida: o JSON de cookies deveria conter uma lista."
            )

    except (json.JSONDecodeError, ValueError, OSError) as ex:
        print(f"⚠️ Arquivo de cookies inválido: {ex}")

        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            caminho_corrompido = (
                caminho + f".corrompido_{timestamp}"
            )
            os.replace(caminho, caminho_corrompido)

            print(
                "🗂️ Arquivo inválido preservado em: "
                f"{caminho_corrompido}"
            )
        except Exception as erro_backup:
            print(
                "⚠️ Não foi possível preservar o arquivo inválido: "
                f"{erro_backup}"
            )

        print("🔐 O login continuará sem reaproveitar cookies.")
        return []

    try:
        navegador.get(SUPERSAPIENS_URL_HOME)
    except Exception:
        pass

    carregados = 0

    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue

        cookie_limpo = {
            chave: valor
            for chave, valor in cookie.items()
            if chave in {
                "name",
                "value",
                "domain",
                "path",
                "expiry",
                "secure",
                "httpOnly",
                "sameSite",
            }
            and valor is not None
        }

        if "expiry" in cookie_limpo:
            try:
                cookie_limpo["expiry"] = int(cookie_limpo["expiry"])
            except (TypeError, ValueError):
                cookie_limpo.pop("expiry", None)

        if cookie_limpo.get("sameSite") not in {
            "Strict",
            "Lax",
            "None",
        }:
            cookie_limpo.pop("sameSite", None)

        try:
            navegador.add_cookie(cookie_limpo)
            carregados += 1
        except Exception:
            continue

    print(
        f"✅ Cookies carregados: {carregados}/{len(cookies)}."
    )

    return cookies


# ======================= EXTRAÇÃO DO JWT (WEB) =======================
def _extrair_jwt_de_texto(texto: str) -> Optional[str]:
    """Tenta localizar um JWT em um texto bruto (JSON/string)."""
    if not isinstance(texto, str):
        return None
    if _parece_jwt(texto):
        return texto
    # chaves comuns onde o token pode aparecer serializado
    for chave in ("access_token", "token", "jwt", "id_token", "Authorization", "auth._token.local", "auth.token"):
        marcador = f'"{chave}":"'
        if marcador in texto:
            pedaco = texto.split(marcador, 1)[-1]
            candidato = pedaco.split('"', 1)[0]
            if _parece_jwt(candidato):
                return candidato
    return None


def extrair_bearer_do_navegador(navegador, cookies: List[dict]) -> Optional[str]:
    """
    Captura o JWT a partir de:
      1) cookies conhecidos; 2) localStorage/sessionStorage; 3) variáveis globais comuns.
    """
    suspeitos = {
        "Authorization", "authorization", "token", "access_token", "id_token",
        "ssoGovBr", "SSOGOVBR", "supersapiens_token", "auth._token.local", "auth.token",
    }

    # 1) cookies
    for c in cookies or []:
        valor = c.get("value", "")
        nome  = c.get("name", "")
        if nome in suspeitos and _parece_jwt(valor):
            return valor
        if isinstance(valor, str) and valor.lower().startswith("bearer "):
            possivel = valor.split(" ", 1)[1].strip()
            if _parece_jwt(possivel):
                return possivel
        if _parece_jwt(valor):
            return valor

    # 2) local/sessionStorage + globais
    try:
        raw = navegador.execute_script("""
          const out = { localStorage:{}, sessionStorage:{}, globals:{} };
          for (let i=0;i<localStorage.length;i++){ const k=localStorage.key(i); out.localStorage[k]=localStorage.getItem(k); }
          for (let i=0;i<sessionStorage.length;i++){ const k=sessionStorage.key(i); out.sessionStorage[k]=sessionStorage.getItem(k); }
          out.globals.__env = (window.__env ? JSON.stringify(window.__env) : null);
          out.globals.__APP_STATE = (window.__APP_STATE ? JSON.stringify(window.__APP_STATE) : null);
          return JSON.stringify(out);
        """)
        store = json.loads(raw)
    except Exception:
        store = {"localStorage": {}, "sessionStorage": {}, "globals": {}}

    def _probe(dct: dict) -> Optional[str]:
        for v in (dct or {}).values():
            if not isinstance(v, str):
                continue
            if v.lower().startswith("bearer "):
                vv = v.split(" ", 1)[1].strip()
                if _parece_jwt(vv):
                    return vv
            if _parece_jwt(v):
                return v
            cand = _extrair_jwt_de_texto(v)
            if cand:
                return cand
        return None

    token = _probe(store.get("localStorage")) or _probe(store.get("sessionStorage"))
    if token:
        return token

    for g in ("__env", "__APP_STATE"):
        gv = (store.get("globals") or {}).get(g)
        if isinstance(gv, str):
            cand = _extrair_jwt_de_texto(gv)
            if cand:
                return cand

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
    Dispara o fluxo de login, salva cookies e tenta extrair o JWT.
    Retorna o token (str) ou None.
    """
    print("🔐 Iniciando login GOV.BR (QR)…")
    ok = login(navegador)
    if ok != 0:
        print("⚠️  login() não confirmou a área logada. Prosseguindo com tentativa de extração…")

    try:
        acessa_divida(navegador)
        time.sleep(2)
        navegador.refresh()
        time.sleep(1.5)
    except Exception:
        pass

    try:
        store_cookies(navegador)
    except Exception:
        pass

    try:
        cookies_atual = navegador.get_cookies()
    except Exception:
        cookies_atual = []

    return extrair_bearer_do_navegador(navegador, cookies_atual)


# ======================= OBTENÇÃO DO TOKEN =======================
def obter_token(forcar_novo: bool = False) -> str:
    """
    Estratégia:
      1) Usa token de arquivo, se ainda válido;
      2) Abre Chrome (preferência visível para facilitar auth), injeta cookies e tenta extrair;
      3) Se necessário, força login por QR, salva token e retorna.
    """
    # 1) Arquivo
    token = None if forcar_novo else carregar_token_de_arquivo()
    if token and token_valido(token):
        return token

    # 2) Navegador
    headless = HEADLESS_DEFAULT
    if headless:
        print("ℹ️  Ativando automation visível para facilitar login.")
        headless = False

    navegador = registrar_navegador_super_sapiens(
        webdriver.Chrome(options=option_navegador(headless))
    )
    try:
        acessa_home(navegador)
        load_cookies(navegador)  # ok se não existir

        # tenta popular storages do app
        try:
            acessa_divida(navegador)
            time.sleep(2)
            navegador.refresh()
            time.sleep(1.5)
        except Exception:
            pass

        # primeira tentativa de captura
        token = extrair_bearer_do_navegador(navegador, navegador.get_cookies())

        # se não encontrou, força login
        try:
            url_atual = navegador.current_url or ""
        except Exception:
            url_atual = ""

        if (not token or not token_valido(token)) or ("/auth/login" in url_atual):
            token = _force_login_and_extract(navegador)

        if not token or not token_valido(token):
            print("❌ Não foi possível capturar JWT após login.")
            raise RuntimeError("Não foi possível obter um JWT válido (arquivo/cookies/login).")

        salvar_token_em_arquivo(token)
        return token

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
