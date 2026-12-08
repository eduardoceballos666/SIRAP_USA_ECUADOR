<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SirapLogo from '@/components/SirapLogo.vue'
import CountryFlag from '@/components/CountryFlag.vue'
import { useAuthStore } from '@/stores/auth'
import { useSessionStore } from '@/stores/session'
import LanguageSwitcher from '@/components/LanguageSwitcher.vue'
import { COUNTRIES } from '@/lib/defaultCountry'
import { language } from '@/i18n'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const session = useSessionStore()
const country = ref(COUNTRIES.includes(route.query.country) ? route.query.country : session.country)
const usuario = ref('operador')
const password = ref('')
const error = ref('')
const loading = ref(false)

async function submit() {
  error.value = ''
  loading.value = true
  try {
    await auth.login(usuario.value, password.value, country.value, language.value)
    router.push({ name: 'recognition', params: { country: country.value } })
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="grid min-h-screen place-items-center bg-navy-900 p-4">
    <div class="w-full max-w-lg">
      <SirapLogo class="mb-6" />
      <form class="card space-y-4" @submit.prevent="submit">
        <h1 class="text-xl font-bold italic">{{ $t("Iniciar sesión en SIRAP") }}</h1>
        <div class="login-profile-fields grid grid-cols-1 items-end gap-3 sm:grid-cols-[minmax(0,4fr)_minmax(0,6fr)]">
          <LanguageSwitcher />
          <div><label class="field-label" for="login-country">{{ $t('País de detección de placas') }}</label>
            <div class="login-country-row">
              <select id="login-country" v-model="country" class="field" :disabled="loading" required>
                <option value="ecuador">{{ $t('Ecuador') }}</option><option value="usa">{{ $t('Estados Unidos') }}</option>
                <option value="canada">{{ $t('canada') }}</option>
              </select>
              <CountryFlag class="login-country-flag" :country="country" />
            </div>
          </div>
        </div>
        <div>
          <label class="field-label" for="u">{{ $t("Usuario") }}</label>
          <input id="u" v-model.trim="usuario" class="field" autocomplete="username" required />
        </div>
        <div>
          <label class="field-label" for="p">{{ $t("Contraseña") }}</label>
          <input id="p" v-model="password" type="password" class="field" autocomplete="current-password" required />
        </div>
        <p v-if="error" class="rounded-lg bg-bad-soft px-3 py-2 text-sm font-semibold text-bad">{{ $t(error) }}</p>
        <button class="btn-primary w-full" :disabled="loading">{{ $t(loading ? 'Ingresando…' : 'Iniciar sesión en SIRAP') }}</button>
      </form>
    </div>
  </div>
</template>

