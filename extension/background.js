'use strict'

async function send(tab, framed = false) {
  let shown = tab.id, problem = 'This page cannot be read. Copy the text and save it in the dashboard.'
  try {
    if (framed) {
      problem = 'Text inside a frame cannot be read. Copy the text and save it in the dashboard.'
      throw new Error(problem)
    }
    const [{result: page}] = await chrome.scripting.executeScript({target: {tabId: tab.id},
      func: () => ({title: String(document.title), url: location.href, text: String(getSelection())})})
    // Firefox puts an error into the result where Chromium rejects.
    if (!page) throw new Error(problem)
    const {port = 8765} = await chrome.storage.local.get('port')
    const address = `http://127.0.0.1:${port}/clip`
    problem = `The dashboard was not found at ${address}. Start it, go back to the page and try again.`
    shown = (await chrome.tabs.create({url: address, windowId: tab.windowId, openerTabId: tab.id})).id
    for (let n = 0; ; n++) {
      const {status, url} = await chrome.tabs.get(shown)
      if (status === 'complete' && url === address) break
      if (n === 100) throw new Error(problem)
      await new Promise(done => setTimeout(done, 100))
    }
    // The tab can move on at any moment, so the text goes to the one document whose address was read here.
    const [{result: found, documentId}] = await chrome.scripting.executeScript({target: {tabId: shown}, func: () => location.href})
    if (found !== address) throw new Error(problem)
    // take() of clip.html. Only a script inside that page can call it, so no other site has this way.
    // A browser without document IDs has only the address to compare, in the same step as the handover.
    const [{result: taken}] = await chrome.scripting.executeScript({target: documentId ? {tabId: shown, documentIds: [documentId]} : {tabId: shown},
      world: 'MAIN', args: [page, address],
      func: (page, address) => location.href === address && (take(page, new URL(page.url).origin), true)})
    if (!taken) throw new Error(problem)
  } catch {
    await chrome.action.setBadgeText({tabId: shown, text: '!'})
    await chrome.action.setTitle({tabId: shown, title: problem})
  }
}

chrome.runtime.onInstalled.addListener(() => chrome.contextMenus.create(
  {id: 'save', title: 'Save the selected text in Second Brain', contexts: ['selection']}))
chrome.contextMenus.onClicked.addListener((info, tab) => send(tab, Boolean(info.frameId)))
// The keyboard command _execute_action arrives here too.
chrome.action.onClicked.addListener(tab => send(tab))
