<script setup>
import { useId } from 'vue'
import { jurisdictions, jurisdictionLabel } from '@/lib/plateIdentity'
defineProps({ country: { type: String, default: 'ecuador' }, jurisdiction: { type: String, default: '' }, disabled: Boolean, lockCountry: Boolean })
const emit = defineEmits(['update:country', 'update:jurisdiction'])
const id = useId()
function changeCountry(event) {
  emit('update:country', event.target.value)
  emit('update:jurisdiction', '')
}
</script>

<template>
  <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
    <div><label class="field-label" :for="id + '-country'">{{ $t('País') }}</label>
      <select :id="id + '-country'" :value="country" class="field" :disabled="disabled || lockCountry" @change="changeCountry">
        <option value="ecuador">{{ $t('Ecuador') }}</option><option value="usa">{{ $t('Estados Unidos') }}</option>
        <option value="canada">{{ $t('canada') }}</option>
      </select></div>
    <div v-if="jurisdictions(country)"><label class="field-label" :for="id + '-state'">{{ $t(jurisdictionLabel(country)) }}</label>
      <select :id="id + '-state'" :value="jurisdiction" class="field" :disabled="disabled" required @change="emit('update:jurisdiction', $event.target.value)">
        <option value="">{{ $t(country === 'canada' ? 'Seleccione provincia o territorio' : 'Seleccione estado emisor') }}</option>
        <option v-for="(name, code) in jurisdictions(country)" :key="code" :value="code">{{ code }} · {{ name }}</option>
      </select></div>
  </div>
</template>
