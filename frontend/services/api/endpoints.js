/**
 * Mapa centralizado de endpoints del backend.
 *
 * Cada clave está nombrada según el recurso y la ruta real que expone el
 * servidor (ver backend/controllers): /api/trading/<symbol>,
 * /api/news/<symbol>, /api/chat, /api/models. Mantener las rutas aquí evita
 * que los strings de URL se dispersen por los servicios y componentes.
 *
 * Todas las rutas son RELATIVAS a la base `/api` definida en httpClient.js
 * (NEXT_PUBLIC_API_BASE_URL), por lo que no repiten el prefijo `/api`.
 */
export const ENDPOINTS = {
  // GET /api/trading/<symbol>?interval=&market=&provider=
  // El symbol va en la ruta: se codifica para soportar indices (^NDX) y
  // futuros de materias primas (GC=F), cuyos caracteres ^ y = no son seguros
  // en un path. Werkzeug decodifica %5E/%3D de vuelta al symbol original.
  trading: (symbol, interval, market, provider) =>
    `/trading/${encodeURIComponent(symbol)}?interval=${interval}&market=${market}&provider=${provider}`,
  tradingProviderPreference: () => `/trading/provider-preference`,

  // GET /api/news/<symbol>?market=
  news: (symbol, market) => `/news/${encodeURIComponent(symbol)}?market=${market}`,

  // GET /api/models  -> listado de modelos de IA disponibles
  models: () => `/models`,

  // POST /api/chat  -> agente de trading (SSE o JSON)
  chat: () => `/chat`,

  chatState: () => `/chat/state`,
  importChatState: () => `/chat/state/import`,
  chatPreferences: () => `/chat/preferences`,
  chatSessions: () => `/chat/sessions`,
  chatSessionMessages: (sessionId) => `/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
  chatSessionWelcome: (sessionId) => `/chat/sessions/${encodeURIComponent(sessionId)}/welcome`,
  chatSessionDraft: (sessionId) => `/chat/sessions/${encodeURIComponent(sessionId)}/draft`,
  chatSession: (sessionId) => `/chat/sessions/${encodeURIComponent(sessionId)}`,

  // POST /api/tts  -> síntesis de voz (ruta usada por el frontend)
  tts: () => `/tts`,

  // ── Quant Sandbox endpoints ──
  sandboxRun: () => `/sandbox/run`,
  sandboxRunStream: () => `/sandbox/run/stream`,
  sandboxStop: () => `/sandbox/stop`,
  sandboxWorkspace: () => `/sandbox/workspace`,
  sandboxFiles: () => `/sandbox/files`,
  sandboxFilesRename: () => `/sandbox/files/rename`,
  sandboxTemplates: () => `/sandbox/templates`,
  sandboxTemplate: (templateId) => `/sandbox/templates/${encodeURIComponent(templateId)}`,
  sandboxLibraries: () => `/sandbox/libraries`,

  // ── User Setup Parameters endpoints ──
  setupParameters: () => `/setups/parameters`,
  setupParametersReset: () => `/setups/parameters/reset`,

  // ── Portfolio endpoints (capa de ejecución Kraken) ──
  // GET /api/portfolio/balances  -> saldos por activo
  // GET /api/portfolio/summary   -> cartera consolidada + ejecuciones
  // GET /api/portfolio/positions -> posiciones con precio en vivo
  portfolioBalances: () => `/portfolio/balances`,
  portfolioSummary: () => `/portfolio/summary`,
  portfolioPositions: () => `/portfolio/positions`,
  portfolioOpenOrders: () => `/portfolio/orders/open`,
  portfolioClosedOrders: () => `/portfolio/orders/closed`,
  portfolioOrder: (txid) => `/portfolio/orders/${encodeURIComponent(txid)}`,
  portfolioTrades: () => `/portfolio/trades`,
  portfolioLedger: () => `/portfolio/ledger`,
  portfolioExecutions: (status) =>
    `/portfolio/executions${status && status !== "ALL" ? `?status=${encodeURIComponent(status)}` : ""}`,
  portfolioBots: () => `/portfolio/bots`,
  portfolioBot: (botId) => `/portfolio/bots/${encodeURIComponent(botId)}`,

  // ── Auth endpoints ──
  authRegister: () => `/auth/register`,
  authLogin:    () => `/auth/login`,
  authRefresh:  () => `/auth/refresh`,
  authLogout:   () => `/auth/logout`,
  authProfile:  () => `/auth/profile`,
}
