import { API_BASE, APPLICATION_KEY } from './constants'
import request, { ApiError } from './client'
import { hwBucket } from '../utils/format'

/**
 * Гостевой сеанс («журнал друга») для обмена ДЗ.
 *
 * Принципы безопасности (обсуждены с владельцем приложения):
 *  • токены и данные друга живут ТОЛЬКО в памяти вкладки — никакого
 *    localStorage, никакого react-query (его кеш персистится в localStorage
 *    на 24 ч и попал бы в хранилище вместе с ответами друга);
 *  • при закрытии вкладки сеанс исчезает сам;
 *  • refresh чужого токена идёт тем же механизмом, что и у основного
 *    клиента, но с собственным состоянием — сессии не пересекаются.
 */

let guest = null // { tokens: {access_token, refresh_token}, info: {…user-info} }
const listeners = new Set()

function emit() {
  for (const fn of listeners) fn(guest)
}

/** Подписка компонента на состояние гостевого сеанса */
export function subscribeGuest(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function getGuest() {
  return guest
}

export function guestLogout() {
  guest = null
  guestHwCache = null
  emit()
}

// ── Базовый запрос от имени гостя ────────────────────────────────────────────
async function guestRaw(path, { method = 'GET', body, params, signal } = {}) {
  let url = API_BASE + path
  if (params) {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    }
    const s = qs.toString()
    if (s) url += `?${s}`
  }

  const headers = { Accept: 'application/json, text/plain, */*' }
  if (guest?.tokens?.access_token) headers['Authorization'] = `Bearer ${guest.tokens.access_token}`

  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  if (!isForm && body !== undefined) headers['Content-Type'] = 'application/json'

  const res = await fetch(url, {
    method,
    headers,
    signal,
    body: body !== undefined ? (isForm ? body : JSON.stringify(body)) : undefined,
  })

  if (res.status === 204) return null
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }

  if (!res.ok) throw new ApiError(res.status, data)
  return data
}

// ── Обновление гостевого токена (однопоточное, как в client.js) ─────────────
let guestRefreshPromise = null

async function guestDoRefresh() {
  if (!guest?.tokens?.refresh_token) throw new ApiError(401, null)
  const data = await guestRaw('/auth/refresh', {
    method: 'POST',
    body: { refresh_token: guest.tokens.refresh_token },
  })
  guest = { ...guest, tokens: data }
  emit()
  return data
}

async function guestRequest(path, options) {
  try {
    return await guestRaw(path, options)
  } catch (e) {
    if (e instanceof ApiError && e.status === 401 && guest?.tokens?.refresh_token) {
      if (!guestRefreshPromise) {
        guestRefreshPromise = guestDoRefresh()
          .catch((err) => {
            guest = null
            emit()
            throw err
          })
          .finally(() => { guestRefreshPromise = null })
      }
      await guestRefreshPromise
      return guestRaw(path, options)
    }
    throw e
  }
}

// ── Вход ─────────────────────────────────────────────────────────────────────
/** Логин под аккаунтом друга. Токены — только в памяти модуля. */
export async function guestLogin(username, password) {
  const tokens = await guestRaw('/auth/login', {
    method: 'POST',
    body: { application_key: APPLICATION_KEY, id_city: null, username, password },
  })
  guest = { tokens, info: null }
  guestHwCache = null // данные прошлого друга не должны переживать смену аккаунта
  emit()
  try {
    const info = await guestRaw('/settings/user-info')
    guest = { tokens, info }
    emit()
    return info
  } catch {
    // без user-info сеанс всё равно жив — просто не покажем ФИО
    return null
  }
}

// ── Списки ДЗ ────────────────────────────────────────────────────────────────
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// Кеш собранных списков в памяти вкладки: полный обход (тип × статус × страницы)
// занимает десятки запросов, и гонять его при каждом открытии страницы сравнения
// нельзя (429). Сбрасывается при входе/выходе друга; «Обновить» идёт мимо кеша.
let guestHwCache = null
let myHwCache = null

// ── Пейсинг и параллельный сбор (ускорение) ─────────────────────────────────
// Прежний сбор шёл строго последовательно: 8 комбинаций (тип × статус) ×
// страницы с паузой после каждого ответа — десятки секунд на журнал.
// Теперь запросы выполняются параллельными потоками, но их СТАРТЫ разнесены
// минимум на paceMs: суммарный темп остаётся безопасным для сервера, а ожидание
// сети перекрывается. При 429 глобальный интервал растёт (адаптивно), при
// успехах плавно возвращается к базовому.
const PACE_MIN = 140
let paceMs = PACE_MIN
let lastStart = 0
let paceChain = Promise.resolve()

/** Очередь стартов: разносим начала запросов по времени, выполнение — параллельно */
function paced(fn) {
  let release
  const gate = new Promise((resolve) => { release = resolve })
  const run = paceChain.then(async () => {
    const wait = lastStart + paceMs - Date.now()
    if (wait > 0) await sleep(wait)
    lastStart = Date.now()
    release() // следующий запрос готовится к старту, не дожидаясь ответа этого
    return fn()
  })
  paceChain = gate
  return run
}

/** Запрос списка с повторами: 429 → экспоненциальная пауза + подъём темпа */
async function listRequest(doFetch, params) {
  for (let attempt = 0; ; attempt++) {
    try {
      const res = await paced(() => doFetch(params))
      if (paceMs > PACE_MIN) paceMs = Math.max(PACE_MIN, paceMs - 10)
      return res
    } catch (e) {
      if (e?.status === 429 && attempt < 4) {
        paceMs = Math.min(2000, Math.round(paceMs * 1.8))
        await sleep(600 * (attempt + 1) + Math.round(Math.random() * 400))
        continue
      }
      throw e
    }
  }
}

/** Пул фиксированной ширины: worker по всем элементам не более limit потоков */
async function pool(items, limit, worker) {
  const results = new Array(items.length)
  let next = 0
  const lane = async () => {
    while (next < items.length) {
      const i = next++
      results[i] = await worker(items[i], i)
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane))
  return results
}

const HW_COMBOS = []
for (const type of [0, 1]) for (const status of [0, 1, 2, 3]) HW_COMBOS.push({ type, status })

/**
 * Полный сбор списка работ одного типа: идём по страницам, пока появляются
 * новые id (сервер повторяет часть работ на каждой странице и не отдаёт
 * признак конца — поведение то же, что у useHomeworkInfinite).
 * Паузы между страницами не нужны: безопасный интервал задаёт общий пейсинг.
 */
async function collectAll(requestFn, { type, status }) {
  const out = []
  const seen = new Set()
  for (let page = 1; page <= 10; page++) {
    const list = await requestFn({ page, status, type })
    const arr = Array.isArray(list) ? list : []
    if (!arr.length) break
    let fresh = false
    for (const it of arr) {
      if (it?.id == null || seen.has(it.id)) continue
      seen.add(it.id)
      out.push(it)
      fresh = true
    }
    if (!fresh) break
  }
  return out
}

/**
 * Все работы гостя (типы ДЗ и ЛР, статусы 0–3) одним вызовом.
 * 8 комбинаций (тип × статус) собираются ПАРАЛЛЕЛЬНО (4 потока) через общий
 * пейсинг — сбор в несколько раз быстрее прежнего последовательного.
 * Возвращает массив { ...item, workType } — без дублей по id.
 * Данные остаются в памяти вызывающего компонента.
 * onProgress(собрано) — для живого счётчика на странице сравнения.
 */
export async function collectGuestHw(force = false, onProgress) {
  if (!force && guestHwCache) return guestHwCache
  const out = []
  const seen = new Set()
  const guestList = (opts) =>
    listRequest((p) => guestRequest('/homework/operations/list', { params: p }), opts)
  await pool(HW_COMBOS, 4, async (combo) => {
    const items = await collectAll(guestList, combo)
    for (const it of items) {
      if (seen.has(it.id)) continue
      seen.add(it.id)
      out.push({ ...it, workType: combo.type })
    }
    onProgress?.(out.length)
  })
  guestHwCache = out
  return out
}

/** Кеш списков друга этой вкладки (для быстрого скачивания с карточки без обхода) */
export function getCachedGuestHw() {
  return guestHwCache
}

/** Сброс кеша «своих» работ: после сдачи ДЗ статусы в кеше устарели */
export function invalidateMyHwCache() {
  myHwCache = null
}

/**
 * То же для ОСНОВНОГО аккаунта — на странице сравнения нужны статусы
 * «моих» работ, а список страницы ДЗ лежит в react-query постранично.
 * Идёт через общий request() клиента: свой Authorization и refresh.
 * Комбинации собираются параллельно; свой и чужой журналы качаются
 * одновременно — общий пейсинг не даёт суммарному темпу превысить лимит.
 */
export async function collectMyHw(force = false, onProgress) {
  if (!force && myHwCache) return myHwCache
  const out = []
  const seen = new Set()
  const myList = (opts) =>
    listRequest((p) => request('/homework/operations/list', { params: p }), opts)
  await pool(HW_COMBOS, 4, async (combo) => {
    const items = await collectAll(myList, combo)
    for (const it of items) {
      if (seen.has(it.id)) continue
      seen.add(it.id)
      out.push({ ...it, workType: combo.type })
    }
    onProgress?.(out.length)
  })
  myHwCache = out
  return out
}

/** Найти работу гостя по id задания (статусы 0–3, оба типа, ранний выход) */
export async function findGuestHw(id, workType) {
  const types = workType === 1 ? [1, 0] : [0, 1] // вероятный тип первым
  const guestList = (opts) =>
    listRequest((p) => guestRequest('/homework/operations/list', { params: p }), opts)
  for (const type of types) {
    for (const status of [0, 1, 2, 3]) {
      const seen = new Set()
      for (let page = 1; page <= 10; page++) {
        const list = await guestList({ page, status, type })
        const arr = Array.isArray(list) ? list : []
        if (!arr.length) break
        const hit = arr.find((it) => it?.id === id)
        if (hit) return { ...hit, workType: type }
        // идём дальше, только если страница принесла новый id (иначе конец списка)
        let fresh = false
        for (const it of arr) {
          if (it?.id != null && !seen.has(it.id)) { seen.add(it.id); fresh = true }
        }
        if (!fresh) break
      }
    }
  }
  return null
}

/** Классификация работы гостя тем же hwBucket, что и для своих */
export function guestBucket(item) {
  return hwBucket(item)
}
