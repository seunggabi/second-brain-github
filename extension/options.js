'use strict'
const port = document.querySelector('input')
chrome.storage.local.get({port: 8765}).then(kept => { port.value = kept.port })
document.querySelector('form').onsubmit = async event => {
  event.preventDefault()
  await chrome.storage.local.set({port: port.valueAsNumber})
  document.querySelector('[role=status]').textContent = 'Saved.'
}
