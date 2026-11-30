// Default to USA until a person chooses another supported profile.
// `storage` is injectable for tests; without it the browser's localStorage is used (and may throw or be absent).
export const COUNTRIES = ['ecuador', 'usa', 'canada']
export const COUNTRY_KEY = 'sirap_country'

export function initialCountry(storage) {
  try {
    const store = storage ?? localStorage
    const saved = store.getItem(COUNTRY_KEY)
    return COUNTRIES.includes(saved) ? saved : 'usa'
  } catch {
    return 'usa'
  }
}
