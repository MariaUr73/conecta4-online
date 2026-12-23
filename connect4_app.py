import json
import random
import uuid
from typing import Dict, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
import uvicorn

app = FastAPI()

# --- LÓGICA DE JUEGO Y BOT MINIMAX ---
FILAS = 6
COLUMNAS = 7
VACIO = 0
JUGADOR1 = 1
JUGADOR2 = 2


def crear_tablero():
    return [[VACIO for _ in range(COLUMNAS)] for _ in range(FILAS)]


def es_columna_valida(tablero, col):
    return tablero[0][col] == VACIO


def obtener_columnas_validas(tablero):
    return [c for c in range(COLUMNAS) if es_columna_valida(tablero, c)]


def soltar_ficha(tablero, col, ficha):
    for r in range(FILAS - 1, -1, -1):
        if tablero[r][col] == VACIO:
            tablero[r][col] = ficha
            return r
    return None


def comprobar_victoria(tablero, ficha):
    for r in range(FILAS):
        for c in range(COLUMNAS - 3):
            if all(tablero[r][c + i] == ficha for i in range(4)):
                return True
    for r in range(FILAS - 3):
        for c in range(COLUMNAS):
            if all(tablero[r + i][c] == ficha for i in range(4)):
                return True
    for r in range(FILAS - 3):
        for c in range(COLUMNAS - 3):
            if all(tablero[r + i][c + i] == ficha for i in range(4)):
                return True
    for r in range(3, FILAS):
        for c in range(COLUMNAS - 3):
            if all(tablero[r - i][c + i] == ficha for i in range(4)):
                return True
    return False


def evaluar_ventana(ventana, ficha_bot):
    ficha_rival = JUGADOR1 if ficha_bot == JUGADOR2 else JUGADOR2
    puntuacion = 0
    c_bot = ventana.count(ficha_bot)
    c_rival = ventana.count(ficha_rival)
    c_vacio = ventana.count(VACIO)

    if c_bot == 4:
        puntuacion += 100000
    elif c_bot == 3 and c_vacio == 1:
        puntuacion += 60
    elif c_bot == 2 and c_vacio == 2:
        puntuacion += 12

    if c_rival == 3 and c_vacio == 1:
        puntuacion -= 140
    elif c_rival == 2 and c_vacio == 2:
        puntuacion -= 30

    return puntuacion


def puntuar_posicion(tablero, ficha_bot):
    puntuacion = 0
    col_centro = [tablero[r][COLUMNAS // 2] for r in range(FILAS)]
    puntuacion += col_centro.count(ficha_bot) * 6

    for r in range(FILAS):
        fila = tablero[r]
        for c in range(COLUMNAS - 3):
            puntuacion += evaluar_ventana(fila[c:c + 4], ficha_bot)
    for c in range(COLUMNAS):
        col = [tablero[r][c] for r in range(FILAS)]
        for r in range(FILAS - 3):
            puntuacion += evaluar_ventana(col[r:r + 4], ficha_bot)
    for r in range(FILAS - 3):
        for c in range(COLUMNAS - 3):
            ventana = [tablero[r + i][c + i] for i in range(4)]
            puntuacion += evaluar_ventana(ventana, ficha_bot)
    for r in range(3, FILAS):
        for c in range(COLUMNAS - 3):
            ventana = [tablero[r - i][c + i] for i in range(4)]
            puntuacion += evaluar_ventana(ventana, ficha_bot)
    return puntuacion


def minimax(tablero, profundidad, alpha, beta, maximizando):
    validas = obtener_columnas_validas(tablero)
    orden_centro = [3, 2, 4, 1, 5, 0, 6]
    validas = [c for c in orden_centro if c in validas]

    victoria_bot = comprobar_victoria(tablero, JUGADOR2)
    victoria_rival = comprobar_victoria(tablero, JUGADOR1)
    if profundidad == 0 or victoria_bot or victoria_rival or len(validas) == 0:
        if victoria_bot:
            return (None, 10000000)
        elif victoria_rival:
            return (None, -10000000)
        elif len(validas) == 0:
            return (None, 0)
        return (None, puntuar_posicion(tablero, JUGADOR2))

    if maximizando:
        max_eval = -float("inf")
        mejor_col = validas[0]
        for col in validas:
            r = soltar_ficha(tablero, col, JUGADOR2)
            _, nueva_eval = minimax(tablero, profundidad - 1, alpha, beta, False)
            tablero[r][col] = VACIO
            if nueva_eval > max_eval:
                max_eval = nueva_eval
                mejor_col = col
            alpha = max(alpha, nueva_eval)
            if alpha >= beta:
                break
        return mejor_col, max_eval
    else:
        min_eval = float("inf")
        mejor_col = validas[0]
        for col in validas:
            r = soltar_ficha(tablero, col, JUGADOR1)
            _, nueva_eval = minimax(tablero, profundidad - 1, alpha, beta, True)
            tablero[r][col] = VACIO
            if nueva_eval < min_eval:
                min_eval = nueva_eval
                mejor_col = col
            beta = min(beta, nueva_eval)
            if alpha >= beta:
                break
        return mejor_col, min_eval


# --- GESTOR DE SALAS MULTIJUGADOR ---
class Sala:
    def __init__(self, codigo: str):
        self.codigo = codigo
        self.jugadores: List[WebSocket] = []
        self.tablero = crear_tablero()
        self.turno = JUGADOR1
        self.terminada = False


salas: Dict[str, Sala] = {}


# --- INTERFAZ WEB (HTML + CSS + JAVASCRIPT RESPONSIVE) ---
HTML_CLIENTE = """
<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>Conecta 4 Online</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { background: #1e222d; color: #fff; display: flex; flex-direction: column; align-items: center; min-height: 100vh; justify-content: center; touch-action: manipulation; }
    
    .contenedor { width: 100%; max-width: 480px; padding: 15px; display: flex; flex-direction: column; align-items: center; }
    h1 { font-size: 2rem; margin-bottom: 12px; letter-spacing: 2px; text-shadow: 0 3px 10px rgba(0,0,0,0.5); }
    
    #estado { font-size: 1.1rem; margin-bottom: 15px; font-weight: 600; color: #94a3b8; text-align: center; min-height: 28px; }
    
    /* Marco del tablero */
    .tablero-wrap {
      position: relative;
      background: #1862c4;
      border-radius: 14px;
      padding: 10px;
      box-shadow: 0 10px 25px rgba(0,0,0,0.5), inset 0 2px 4px #5097f5, inset 0 -4px 8px #0d3b7a;
      width: 100%;
      aspect-ratio: 7 / 6;
      display: grid;
      grid-template-columns: repeat(7, 1fr);
      grid-template-rows: repeat(6, 1fr);
      gap: 6px;
    }
    
    .columna-click {
      position: absolute;
      top: 0;
      bottom: 0;
      cursor: pointer;
      z-index: 10;
    }
    
    .celda {
      position: relative;
      border-radius: 50%;
      background: #121620;
      box-shadow: inset 0 4px 6px rgba(0,0,0,0.8), 0 1px 1px #3b82f6;
      overflow: hidden;
    }
    
    .ficha {
      width: 100%;
      height: 100%;
      border-radius: 50%;
      transform: translateY(-500px);
      transition: transform 0.35s cubic-bezier(0.35, 1.35, 0.65, 1);
    }
    .ficha.caer { transform: translateY(0); }
    
    .roja {
      background: radial-gradient(circle at 35% 35%, #f87171, #dc2626 60%, #991b1b);
      box-shadow: inset 0 0 0 4px #7f1d1d;
    }
    .amarilla {
      background: radial-gradient(circle at 35% 35%, #fde047, #eab308 60%, #a16207);
      box-shadow: inset 0 0 0 4px #78350f;
    }

    /* Menú y controles */
    .panel { display: flex; flex-direction: column; gap: 10px; width: 100%; margin-top: 15px; }
    .btn { background: #2563eb; color: white; border: none; padding: 12px 18px; border-radius: 10px; font-size: 1rem; font-weight: bold; cursor: pointer; transition: 0.2s; box-shadow: 0 4px 12px rgba(37,99,235,0.3); }
    .btn:active { transform: scale(0.97); }
    .btn-verde { background: #16a34a; box-shadow: 0 4px 12px rgba(22,163,74,0.3); }
    .btn-secundario { background: #334155; }
    
    .input-sala { padding: 12px; border-radius: 8px; border: 2px solid #475569; background: #0f172a; color: white; font-size: 1.1rem; text-transform: uppercase; text-align: center; letter-spacing: 3px; font-weight: bold; }
  </style>
</head>
<body>
  <div class="contenedor">
    <h1>CONECTA 4</h1>
    <div id="estado">Elige modo de juego</div>

    <div class="tablero-wrap" id="tablero">
      <!-- 42 celdas generadas dinámicamente -->
    </div>

    <!-- Menú Principal -->
    <div class="panel" id="menu-principal">
      <button class="btn btn-verde" onclick="iniciarModo('bot')">🤖 1 vs BOT (Inteligente)</button>
      <button class="btn" onclick="iniciarModo('local')">👥 1 vs 1 (Mismo Móvil)</button>
      <button class="btn btn-secundario" onclick="mostrarMenuOnline()">🌐 Jugar Online con Amigo</button>
    </div>

    <!-- Menú Online -->
    <div class="panel" id="menu-online" style="display: none;">
      <button class="btn btn-verde" onclick="crearSalaOnline()">➕ Crear Nueva Sala</button>
      <input type="text" id="codigo-sala" class="input-sala" maxlength="4" placeholder="CÓDIGO (EJ: AB12)">
      <button class="btn" onclick="unirseASala()">🔗 Unirse a Sala</button>
      <button class="btn btn-secundario" onclick="volverMenu()">⬅ Volver</button>
    </div>

    <!-- Botón reiniciar durante partida -->
    <div class="panel" id="menu-juego" style="display: none;">
      <button class="btn btn-secundario" onclick="volverMenu()">🔄 Menú Principal</button>
    </div>
  </div>

  <script>
    const FILAS = 6, COLUMNAS = 7;
    let tablero = Array(FILAS).fill(null).map(() => Array(COLUMNAS).fill(0));
    let modoActual = null;
    let turno = 1; // 1 = Rojo, 2 = Amarillo
    let miNumeroJugador = 1;
    let juegoTerminado = false;
    let websocket = null;

    // Inicializar rejilla visual
    const tableroDOM = document.getElementById('tablero');
    for (let r = 0; r < FILAS; r++) {
      for (let c = 0; c < COLUMNAS; c++) {
        const celda = document.createElement('div');
        celda.className = 'celda';
        celda.id = `celda-${r}-${c}`;
        tableroDOM.appendChild(celda);
      }
    }

    // Columnas interactivas
    for (let c = 0; c < COLUMNAS; c++) {
      const colDiv = document.createElement('div');
      colDiv.className = 'columna-click';
      colDiv.style.left = `${(c / COLUMNAS) * 100}%`;
      colDiv.style.width = `${(1 / COLUMNAS) * 100}%`;
      colDiv.onclick = () => tirarEnColumna(c);
      tableroDOM.appendChild(colDiv);
    }

    function reiniciarTablero() {
      tablero = Array(FILAS).fill(null).map(() => Array(COLUMNAS).fill(0));
      for (let r = 0; r < FILAS; r++) {
        for (let c = 0; c < COLUMNAS; c++) {
          const celda = document.getElementById(`celda-${r}-${c}`);
          celda.innerHTML = '';
        }
      }
      juegoTerminado = false;
      turno = 1;
    }

    function animarFicha(r, c, jugador) {
      const celda = document.getElementById(`celda-${r}-${c}`);
      const ficha = document.createElement('div');
      ficha.className = `ficha ${jugador === 1 ? 'roja' : 'amarilla'}`;
      celda.appendChild(ficha);
      setTimeout(() => ficha.classList.add('caer'), 20);
    }

    function iniciarModo(modo) {
      modoActual = modo;
      reiniciarTablero();
      document.getElementById('menu-principal').style.display = 'none';
      document.getElementById('menu-online').style.display = 'none';
      document.getElementById('menu-juego').style.display = 'flex';
      actualizarEstado();
    }

    function volverMenu() {
      if (websocket) { websocket.close(); websocket = null; }
      reiniciarTablero();
      document.getElementById('menu-principal').style.display = 'flex';
      document.getElementById('menu-online').style.display = 'none';
      document.getElementById('menu-juego').style.display = 'none';
      document.getElementById('estado').innerText = "Elige modo de juego";
    }

    function mostrarMenuOnline() {
      document.getElementById('menu-principal').style.display = 'none';
      document.getElementById('menu-online').style.display = 'flex';
    }

    function actualizarEstado() {
      const estadoDOM = document.getElementById('estado');
      if (juegoTerminado) return;

      if (modoActual === 'bot') {
        estadoDOM.innerText = turno === 1 ? "Tu turno (🔴 Rojo)" : "🤖 El BOT está pensando...";
      } else if (modoActual === 'local') {
        estadoDOM.innerText = turno === 1 ? "Turno: Jugador 1 (🔴 Rojo)" : "Turno: Jugador 2 (🟡 Amarillo)";
      } else if (modoActual === 'online') {
        estadoDOM.innerText = turno === miNumeroJugador ? "¡Es tu turno!" : "Esperando jugada rival...";
      }
    }

    async function tirarEnColumna(c) {
      if (juegoTerminado) return;
      if (modoActual === 'online' && turno !== miNumeroJugador) return;
      if (modoActual === 'bot' && turno === 2) return;

      if (modoActual === 'online') {
        websocket.send(JSON.stringify({ accion: "tirar", columna: c }));
        return;
      }

      // Jugada local / bot
      procesarTirada(c, turno);

      if (modoActual === 'bot' && !juegoTerminado && turno === 2) {
        actualizarEstado();
        // Llamar al BOT en Python
        const res = await fetch('/api/bot_move', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ tablero })
        });
        const data = await res.json();
        if (data.columna !== null) {
          setTimeout(() => procesarTirada(data.columna, 2), 250);
        }
      }
    }

    function procesarTirada(c, jugador) {
      // Buscar fila más baja
      let filaDestino = -1;
      for (let r = FILAS - 1; r >= 0; r--) {
        if (tablero[r][c] === 0) {
          filaDestino = r;
          break;
        }
      }
      if (filaDestino === -1) return; // Columna llena

      tablero[filaDestino][c] = jugador;
      animarFicha(filaDestino, c, jugador);

      if (comprobarVictoria(jugador)) {
        juegoTerminado = true;
        const nombre = jugador === 1 ? "Rojo" : (modoActual === 'bot' ? "BOT" : "Amarillo");
        document.getElementById('estado').innerText = `🎉 ¡GANA ${nombre}!`;
        return;
      }

      if (tablero.every(row => row.every(val => val !== 0))) {
        juegoTerminado = true;
        document.getElementById('estado').innerText = "¡EMPATE!";
        return;
      }

      turno = turno === 1 ? 2 : 1;
      actualizarEstado();
    }

    function comprobarVictoria(ficha) {
      for (let r = 0; r < FILAS; r++) {
        for (let c = 0; c < COLUMNAS - 3; c++) {
          if ([0,1,2,3].every(i => tablero[r][c+i] === ficha)) return true;
        }
      }
      for (let r = 0; r < FILAS - 3; r++) {
        for (let c = 0; c < COLUMNAS; c++) {
          if ([0,1,2,3].every(i => tablero[r+i][c] === ficha)) return true;
        }
      }
      for (let r = 0; r < FILAS - 3; r++) {
        for (let c = 0; c < COLUMNAS - 3; c++) {
          if ([0,1,2,3].every(i => tablero[r+i][c+i] === ficha)) return true;
        }
      }
      for (let r = 3; r < FILAS; r++) {
        for (let c = 0; c < COLUMNAS - 3; c++) {
          if ([0,1,2,3].every(i => tablero[r-i][c+i] === ficha)) return true;
        }
      }
      return false;
    }

    // --- CONEXIÓN MULTIJUGADOR WEBSOCKET ---
    function conectarSala(codigo, esCreador) {
      const protocolo = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      websocket = new WebSocket(`${protocolo}//${window.location.host}/ws/${codigo}`);

      websocket.onopen = () => {
        iniciarModo('online');
        document.getElementById('estado').innerText = esCreador ? `Sala: ${codigo} (Esperando amigo...)` : "Conectado a la sala...";
      };

      websocket.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.tipo === 'inicio') {
          miNumeroJugador = msg.jugador;
          turno = 1;
          document.getElementById('estado').innerText = miNumeroJugador === 1 ? `¡Rival conectado! Eres 🔴 Rojo` : `¡Conectado! Eres 🟡 Amarillo`;
        } else if (msg.tipo === 'jugada') {
          procesarTirada(msg.columna, msg.jugador);
        } else if (msg.tipo === 'desconexion') {
          document.getElementById('estado').innerText = "Tu rival se ha desconectado.";
          juegoTerminado = true;
        }
      };
    }

    function crearSalaOnline() {
      const codigo = Math.random().toString(36).substring(2, 6).toUpperCase();
      conectarSala(codigo, true);
    }

    function unirseASala() {
      const codigo = document.getElementById('codigo-sala').value.trim().toUpperCase();
      if (codigo.length === 4) {
        conectarSala(codigo, false);
      } else {
        alert("Introduce un código de 4 letras.");
      }
    }
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def inicio():
    return HTML_CLIENTE


@app.post("/api/bot_move")
async def bot_move(datos: dict):
    tablero = datos.get("tablero")
    col, _ = minimax(tablero, 4, -float("inf"), float("inf"), True)
    if col is None:
        validas = obtener_columnas_validas(tablero)
        col = random.choice(validas) if validas else None
    return {"columna": col}


@app.websocket("/ws/{codigo}")
async def websocket_sala(ws: WebSocket, codigo: str):
    await ws.accept()
    if codigo not in salas:
        salas[codigo] = Sala(codigo)
    sala = salas[codigo]

    if len(sala.jugadores) >= 2:
        await ws.send_text(json.dumps({"tipo": "error", "mensaje": "Sala llena"}))
        await ws.close()
        return

    sala.jugadores.append(ws)
    jugador_num = len(sala.jugadores)

    if len(sala.jugadores) == 2:
        # Notificar a ambos jugadores para arrancar
        await sala.jugadores[0].send_text(json.dumps({"tipo": "inicio", "jugador": 1}))
        await sala.jugadores[1].send_text(json.dumps({"tipo": "inicio", "jugador": 2}))

    try:
        while True:
            datos_raw = await ws.receive_text()
            datos = json.loads(datos_raw)

            if datos.get("accion") == "tirar":
                col = datos.get("columna")
                # Retransmitir la jugada a ambos jugadores de la sala
                for j in sala.jugadores:
                    await j.send_text(json.dumps({
                        "tipo": "jugada",
                        "columna": col,
                        "jugador": jugador_num
                    }))
    except WebSocketDisconnect:
        sala.jugadores.remove(ws)
        for j in sala.jugadores:
            await j.send_text(json.dumps({"tipo": "desconexion"}))
        if len(sala.jugadores) == 0 and codigo in salas:
            del salas[codigo]


if __name__ == "__main__":
    print("Servidor iniciado en http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)