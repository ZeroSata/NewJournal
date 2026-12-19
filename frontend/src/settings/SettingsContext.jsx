import React, { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { SETTINGS_KEY } from '../api/constants'

const DEFAULTS = {
  theme: 'system',    // 'light' | 'dark' | 'system'
  lang: 'ru',         // 'ru' | 'en'
  autoRateMode: 'off', // 'off' | 'auto' | 'confirm'
  autoRateMark: 5,     // какая оценка ставится (только 4–5 для авто)
  deadlineNotify: false, // Web Notifications о дедлайнах
  compactHomework: false,
  takeHwEnabled: false, // обмен ДЗ с другом: по умолчанию выключен, кнопки скрыты
  takeHwMode: 'modal', // 'modal' | 'compare' — как открывать обмен ДЗ с другом
  mobileNav: 'bottom', // 'bottom' | 'drawer' — меню на телефоне: панель снизу или выезд слева
  hiddenNav: [],       // id пунктов сайдбара, скрытых пользователем
}

const SettingsContext = createContext(null)

function applyTheme(theme) {
  const dark =
    theme === 'dark' ||
    (theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  return dark ? 'dark' : 'light'
}

export function SettingsProvider({ children }) {
  const [settings, setSettings] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}')
      // миграция: старый boolean autoRate → autoRateMode
      if (typeof saved.autoRate === 'boolean') {
        saved.autoRateMode = saved.autoRate ? 'auto' : 'off'
        delete saved.autoRate
      }
      return { ...DEFAULTS, ...saved }
    } catch {
      return { ...DEFAULTS }
    }
  })

  useEffect(() => {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings))
    document.documentElement.lang = settings.lang
  }, [settings])

  // Следим за системной темой, если выбран режим "как в системе"
  useEffect(() => {
    if (settings.theme !== 'system') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => applyTheme('system')
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [settings.theme])

  // Применяем тему при любом изменении
  useEffect(() => {
    applyTheme(settings.theme)
  }, [settings.theme])

  const value = useMemo(() => {
    const update = (patch) => setSettings((s) => ({ ...s, ...patch }))
    const resolvedTheme = applyTheme(settings.theme)
    const hiddenNav = Array.isArray(settings.hiddenNav) ? settings.hiddenNav : []
    return {
      settings,
      update,
      resolvedTheme,
      hiddenNav,
      setTheme: (theme) => update({ theme }),
      setLang: (lang) => update({ lang }),
      setAutoRateMode: (autoRateMode) => update({ autoRateMode }),
      setAutoRateMark: (autoRateMark) => update({ autoRateMark }),
      setDeadlineNotify: (deadlineNotify) => update({ deadlineNotify }),
      setTakeHwEnabled: (takeHwEnabled) => update({ takeHwEnabled }),
      setTakeHwMode: (takeHwMode) => update({ takeHwMode }),
      // Меню на телефоне: 'bottom' (нижняя панель) | 'drawer' (выезд слева)
      setMobileNav: (mobileNav) => update({ mobileNav: mobileNav === 'drawer' ? 'drawer' : 'bottom' }),
      // Показать/скрыть пункт меню сайдбара
      toggleNav: (id) =>
        setSettings((s) => {
          const cur = Array.isArray(s.hiddenNav) ? s.hiddenNav : []
          return { ...s, hiddenNav: cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id] }
        }),
      showAllNav: () => update({ hiddenNav: [] }),
    }
  }, [settings])

  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>
}

export function useSettings() {
  return useContext(SettingsContext)
}
