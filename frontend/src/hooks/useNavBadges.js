import { useQuery } from '@tanstack/react-query'
import { useAuth } from '../auth/AuthContext'
import { useDeadlines } from './useDeadlines'
import { apiCounters, apiSignalCountUnread, apiHomeworkCounters, apiLibraryCounters } from '../api/endpoints'
import { qk } from '../api/queryKeys'

/**
 * Счётчики для бейджей навигации (ДЗ / Материалы / Обращения).
 * Один источник — сайдбар и нижняя панель на телефоне показывают одни
 * и те же цифры. Запросы дедуплицируются React Query: подключение хука
 * в двух компонентах НЕ удваивает обращения к API.
 */
export function useNavBadges() {
  const { user } = useAuth()

  const { data: counters } = useQuery({
    queryKey: qk.pageCounters,
    queryFn: () => apiCounters(0),
    staleTime: 5 * 60 * 1000,
    retry: 1,
  })
  const { data: hwCounters } = useQuery({
    queryKey: qk.hwCounters,
    queryFn: apiHomeworkCounters,
    staleTime: 5 * 60 * 1000,
    retry: 1,
  })
  const { data: libCounters } = useQuery({
    queryKey: qk.libraryCounters,
    queryFn: apiLibraryCounters,
    staleTime: 15 * 60 * 1000,
    retry: 0,
  })
  const { data: signalUnread } = useQuery({
    queryKey: qk.signalUnread,
    queryFn: apiSignalCountUnread,
    staleTime: 5 * 60 * 1000,
    retry: 1,
  })
  const { data: deadlines } = useDeadlines(user?.current_group_id)

  const badge = (id) => {
    if (id === 'homework') {
      // новые ДЗ из общих счётчиков меню (type 100)
      const item = Array.isArray(counters) ? counters.find((c) => c.counter_type === 100) : null
      if (item?.counter > 0) return item.counter
      // запасной вариант: текущие ДЗ из /count/homework (type 3)
      const hw = Array.isArray(hwCounters) ? hwCounters.find((c) => c.counter_type === 3) : null
      return hw?.counter > 0 ? hw.counter : null
    }
    if (id === 'materials') {
      const item = Array.isArray(counters) ? counters.find((c) => c.counter_type === 400) : null
      if (item?.counter > 0) return item.counter
      // запасной вариант: сумма новых материалов из /count/library
      const n = (Array.isArray(libCounters) ? libCounters : []).reduce((s, c) => s + (c.new_count || 0), 0)
      return n > 0 ? n : null
    }
    if (id === 'signals') {
      const n = Number(signalUnread?.counter)
      return n > 0 ? n : null
    }
    return null
  }

  return { badge, dueToday: deadlines?.dueToday?.length || 0 }
}
