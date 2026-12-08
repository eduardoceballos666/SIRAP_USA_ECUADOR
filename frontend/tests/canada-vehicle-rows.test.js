import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const view = readFileSync(new URL('../src/views/RecognitionView.vue', import.meta.url), 'utf8')
const css = readFileSync(new URL('../src/style.css', import.meta.url), 'utf8')

test('the Canadian vehicle rows keep long labels such as "Transmission" inside their column', () => {
  assert.match(view, /<div v-if="session\.country === 'canada'" class="vehicle-extra-row"><dt>\{\{ \$t\('Provincia o territorio'\) \}\}<\/dt>/)
  assert.match(view, /<div v-for="\[label, value\] in canadaRows" :key="label" class="vehicle-extra-row"><dt>/)
  assert.match(css, /\.vehicle-rows > \.vehicle-extra-row \{ grid-template-columns:104px minmax\(0,1fr\); \}/)
  assert.match(css, /\.vehicle-rows > \.vehicle-extra-row dt \{ font-size:15px;/)
})
