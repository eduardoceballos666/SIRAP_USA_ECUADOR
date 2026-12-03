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

test('the Canadian panel names the source of the vehicle data, or why there is none', async () => {
  const { canadaLookupStatus, canadaVehicleRows } = await import('../src/lib/vehicleDetails.js')
  assert.equal(canadaLookupStatus({ externa: 'encontrado', proveedor: 'regcheck' }), 'Datos de RegCheck y del registro local de Canadá.')
  assert.equal(canadaLookupStatus({ externa: 'encontrado', proveedor: 'carsxe' }), 'Datos de CarsXE y del registro local de Canadá.')
  assert.equal(canadaLookupStatus({ externa: 'desactivado' }), 'Consulta al registro local de Canadá completada.')
  assert.match(canadaLookupStatus({ externa: 'sin_credenciales' }), /no tiene credenciales/)
  assert.match(canadaLookupStatus({ externa: 'no_credit' }), /créditos/)
  assert.match(canadaLookupStatus({ externa: 'http_503' }), /no respondió/)
  for (const status of ['not_found', 'access_denied', 'rate_limited', 'invalid_input']) {
    assert.match(canadaLookupStatus({ externa: status }), /[Ss]e muestran los datos locales disponibles\.$/, status)
  }
  assert.deepEqual(canadaVehicleRows({ vin: '3VWE57BU5KM219002', carroceria: 'Sedan', motor: ' ', traccion: 'FWD' }),
    [['VIN', '3VWE57BU5KM219002'], ['Carrocería', 'Sedan'], ['Tracción', 'FWD']])
  assert.deepEqual(canadaVehicleRows(null), [])
})

test('the Canadian status messages and row labels exist in the six interface languages', async () => {
  const { readFileSync } = await import('node:fs')
  const view = readFileSync(new URL('../src/views/RecognitionView.vue', import.meta.url), 'utf8')
  assert.match(view, /canadaLookupStatus\(result\.fuentes\)/)
  assert.match(view, /v-for="\[label, value\] in canadaRows"/)
  assert.doesNotMatch(view, /ServiceOntario/)
  for (const [locale, engine] of Object.entries({ en: 'Engine', es: 'Motor', pt: 'Motor', fr: 'Moteur', de: 'Motor', it: 'Motore' })) {
    setLanguage(locale)
    assert.equal(t('Motor'), engine)
    if (locale !== 'es') assert.notEqual(t('Datos de RegCheck y del registro local de Canadá.'), 'Datos de RegCheck y del registro local de Canadá.')
  }
  setLanguage('en')
})
