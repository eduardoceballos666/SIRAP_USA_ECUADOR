import test from 'node:test'
import assert from 'node:assert/strict'
import { jurisdictions, plateKey, profilePayload, usaLookupInputs } from '../src/lib/plateIdentity.js'
import { initialCountry } from '../src/lib/defaultCountry.js'
import { pendingOperationKey } from '../src/lib/operationRecovery.js'
import { flagSize } from '../src/lib/flags.js'
import { t, setLanguage } from '../src/i18n.js'

test('Canadian country, region, storage and provider identities stay scoped', () => {
  assert.equal(Object.keys(jurisdictions('canada')).length, 13)
  assert.equal(plateKey('DEMO-123', 'canada', 'on'), 'CA:ON:DEMO123')
  assert.equal(plateKey('DEMO-123', 'canada', 'CA'), '')
  assert.equal(usaLookupInputs('canada', 'DEMO123', 'ON'), null)
  assert.deepEqual(profilePayload('canada', 'qc'), { country: 'canada', jurisdiction: 'QC' })
  assert.equal(initialCountry({ getItem: () => 'canada' }), 'canada')
  assert.notEqual(pendingOperationKey({ usuario: 'test', country: 'usa' }),
    pendingOperationKey({ usuario: 'test', country: 'canada' }))
  assert.equal(flagSize('canada').width / flagSize('canada').height, 2)
})

test('the Canadian profile is named in each interface language', () => {
  for (const [locale, name] of Object.entries({ en: 'Canada', es: 'Canadá', pt: 'Canadá', fr: 'Canada', de: 'Kanada', it: 'Canada' })) {
    setLanguage(locale)
    assert.equal(t('canada'), name)
  }
})
