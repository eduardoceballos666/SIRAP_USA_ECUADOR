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

test('an Ontario plate gets the ServiceOntario button; other provinces and other countries do not', async () => {
  const { serviceOntarioRecordUrl, serviceOntarioSerial, SERVICEONTARIO_VEHICLE_RECORD_URL } = await import('../src/lib/vehicleDetails.js')
  assert.equal(SERVICEONTARIO_VEHICLE_RECORD_URL, 'https://www.ontario.ca/page/uncertified-vehicle-record')
  assert.equal(serviceOntarioRecordUrl('cabc 123', 'on'), SERVICEONTARIO_VEHICLE_RECORD_URL)
  for (const [plate, province] of [['CABC123', 'QC'], ['CABC123', ''], ['', 'ON'], ['---', 'ON'], [null, null]]) {
    assert.equal(serviceOntarioRecordUrl(plate, province), '', `${plate}/${province}`)
  }
  // only letters and digits are copied for pasting, and the address never carries the plate
  assert.equal(serviceOntarioSerial(' ab-12/3? '), 'AB123')
})

test('the ServiceOntario button opens the official page in a new tab and copies the plate', async () => {
  const { readFileSync } = await import('node:fs')
  const view = readFileSync(new URL('../src/views/RecognitionView.vue', import.meta.url), 'utf8')
  const button = view.match(/<a\s[^>]*v-if="serviceOntarioUrl"[^>]*>/)
  assert.ok(button, 'button missing')
  for (const part of [/target="_blank"/, /rel="noopener noreferrer"/, /@click="copyPlateForServiceOntario"/, /:href="serviceOntarioUrl"/]) {
    assert.match(button[0], part)
  }
  assert.match(view, /const serviceOntarioUrl = computed\(\(\) => \(isCanada\.value \? serviceOntarioRecordUrl/)
  for (const [locale, text] of Object.entries({ en: 'Look Up the Vehicle on ServiceOntario', es: 'Consultar el vehículo en ServiceOntario',
    pt: 'Consultar o veículo no ServiceOntario', fr: 'Rechercher le véhicule sur ServiceOntario', de: 'Fahrzeug bei ServiceOntario abfragen',
    it: 'Cerca il veicolo su ServiceOntario' })) {
    setLanguage(locale)
    assert.equal(t('Consultar el vehículo en ServiceOntario'), text)
    assert.notEqual(t('ServiceOntario solo tiene registros de placas de Ontario.'), '')
  }
  setLanguage('en')
})
