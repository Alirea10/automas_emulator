import { createApp, type App as VueApp } from 'vue'
import Antd from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'

import EmulatorManagerPage from './EmulatorManagerPage.vue'

class EmulatorManagerElement extends HTMLElement {
  private app: VueApp<Element> | null = null
  private mountPoint: HTMLDivElement | null = null

  connectedCallback() {
    if (this.app) {
      return
    }

    this.mountPoint = document.createElement('div')
    this.mountPoint.className = 'emulator-plugin-root'
    this.appendChild(this.mountPoint)

    this.app = createApp(EmulatorManagerPage)
    this.app.use(Antd)
    this.app.mount(this.mountPoint)
  }

  disconnectedCallback() {
    this.app?.unmount()
    this.app = null
    this.mountPoint?.remove()
    this.mountPoint = null
  }
}

if (!customElements.get('emulator-manager-page')) {
  customElements.define('emulator-manager-page', EmulatorManagerElement)
}
