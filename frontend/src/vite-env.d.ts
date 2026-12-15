/// <reference types="vite/client" />
interface ImportMetaEnv {
  readonly VITE_API_MODE?: 'mock' | 'real'
  readonly VITE_API_BASE?: string
  readonly VITE_DEMO_ROLE_SWITCHER?: string
  readonly VITE_DEMO_PASSWORD?: string
  readonly VITE_MOCK_SAMPLES_URL?: string
}
