import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { language, setLanguage, t } from '../src/i18n.js'

const login = readFileSync(new URL('../src/views/LoginView.vue', import.meta.url), 'utf8')

test('the login title (in italics) and button read "Sign in to SIRAP"; the selector "Plate Detection Country"', () => {
  assert.match(login, /<h1 class="[^"]*\bitalic\b[^"]*">\{\{ \$t\("Iniciar sesión en SIRAP"\) \}\}<\/h1>/)
  assert.match(login, /<button class="btn-primary w-full" :disabled="loading">\{\{ \$t\(loading \? 'Ingresando…' : 'Iniciar sesión en SIRAP'\) \}\}<\/button>/)
  assert.match(login, /<label class="field-label" for="login-country">\{\{ \$t\('País de detección de placas'\) \}\}<\/label>/)
  // Room for the longer label: a wider card, and on a phone language and country one under the other.
  assert.match(login, /<div class="w-full max-w-lg">/)
  assert.match(login, /class="login-profile-fields grid grid-cols-1 [^"]*\bsm:grid-cols-\[minmax\(0,4fr\)_minmax\(0,6fr\)\]/)
})

test('both login labels are translated in the six languages, and the other screens keep "Country"', () => {
  const initial = language.value
  try {
    for (const [locale, title, label, country] of [
      ['en', 'Sign in to SIRAP', 'Plate Detection Country', 'Country'],
      ['es', 'Iniciar sesión en SIRAP', 'País de detección de placas', 'País'],
      ['pt', 'Entrar no SIRAP', 'País de detecção de placas', 'País'],
      ['fr', 'Se connecter à SIRAP', 'Pays de détection des plaques', 'Pays'],
      ['de', 'Bei SIRAP anmelden', 'Land der Kennzeichenerkennung', 'Land'],
      ['it', 'Accedi a SIRAP', 'Paese di rilevamento targhe', 'Paese'],
    ]) {
      setLanguage(locale)
      assert.equal(t('Iniciar sesión en SIRAP'), title, locale)
      assert.equal(t('País de detección de placas'), label, locale)
      assert.equal(t('País'), country, locale)
    }
  } finally {
    setLanguage(initial)
  }
})
