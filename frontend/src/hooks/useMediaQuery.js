import { useEffect, useState } from 'react'

/**
 * Реактивный media-query: useMediaQuery('(max-width: 920px)') → true/false.
 * Слушатель снимается при размонтировании; при смене query значение
 * пересчитывается. На сервере/в тестах без window — false.
 */
export default function useMediaQuery(query) {
  const [matches, setMatches] = useState(() =>
    typeof window !== 'undefined' ? window.matchMedia(query).matches : false
  )

  useEffect(() => {
    const mq = window.matchMedia(query)
    const onChange = (e) => setMatches(e.matches)
    // значение могло устареть, пока менялся query
    setMatches(mq.matches)
    mq.addEventListener?.('change', onChange)
    return () => mq.removeEventListener?.('change', onChange)
  }, [query])

  return matches
}
