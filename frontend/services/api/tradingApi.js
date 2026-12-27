/**
 * Servicio de datos de trading: snapshot de indicadores para un símbolo.
 * Habla con GET /api/trading/<symbol> a través del cliente HTTP con reintentos
 * y autenticación Bearer JWT automática.
 */
import { httpRequest } from "./httpClient"
import { ENDPOINTS } from "./endpoints"

const YAHOO_ONLY_STOCK_SYMBOLS = new Set(["^NDX", "GC=F", "EURUSD=X"])
const CRYPTO_SPOT_SYMBOLS = new Set([
  "BTCUSDT", "ETHUSDT", "SOLUSDT", "PEPEUSDT",
  "BNBUSDT", "DOGEUSDT", "XRPUSDT", "SHIBUSDT",
])
const STOCK_SYMBOLS = new Set([
  "AAPL", "MSFT", "NVDA", "TSLA", "AMZN", "GOOGL",
  "META", "NFLX", "AMD", "INTC", "LMT",
  "^NDX", "GC=F", "EURUSD=X",
])

export function getStockDataProvider(symbol) {
  return YAHOO_ONLY_STOCK_SYMBOLS.has(symbol) ? "yahoo" : "alpaca"
}

export function inferMarketFromSymbol(symbol, fallbackMarket = "crypto") {
  const sym = String(symbol || "").trim().toUpperCase()
  if (!sym) return fallbackMarket
  if (STOCK_SYMBOLS.has(sym)) return "stock"
  if (sym.endsWith("-PERP")) return "crypto_perp"
  if (CRYPTO_SPOT_SYMBOLS.has(sym) || sym.endsWith("USDT")) return "crypto"
  return fallbackMarket
}

export function resolveMarketProvider(
  symbol,
  market = "crypto",
  preferredCryptoProvider = "coinbase",
) {
  const sym = String(symbol || "").trim().toUpperCase()
  if (market === "stock") {
    return getStockDataProvider(sym)
  }
  if (market === "crypto_perp") {
    return "kraken"
  }
  return ["coinbase", "binance", "kraken"].includes(preferredCryptoProvider)
    ? preferredCryptoProvider
    : "coinbase"
}

export const fetchTradingData = async (
  symbol,
  interval = "15m",
  market = "crypto",
  provider = "coinbase",
) => {
  if (!symbol) throw new Error("symbol is required")
  const resolvedProvider = resolveMarketProvider(symbol, market, provider)
  return httpRequest(
    ENDPOINTS.trading(symbol, interval, market, resolvedProvider),
    { timeout: 30000, retries: 2 },
  )
}

export function fetchTradingProviderPreference() {
  return httpRequest(ENDPOINTS.tradingProviderPreference(), {
    retries: 0,
  })
}

export function saveTradingProviderPreference(provider) {
  return httpRequest(ENDPOINTS.tradingProviderPreference(), {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: { crypto_provider: provider },
    retries: 0,
  })
}
