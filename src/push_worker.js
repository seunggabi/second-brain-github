// Show a push message, and open the dashboard after a click on it. Nothing else: no page and no note is kept here.
'use strict'
addEventListener('push', event => {
  // The message is one of two words. No text of a note reaches a browser this way.
  const body = event.data?.text() === 'try' ? 'This is a test. Your reminders will look like this.' : 'Something is due. Your dashboard shows what.'
  event.waitUntil(registration.showNotification('Second Brain', {body, tag:'second-brain', renotify:true}))
})
addEventListener('notificationclick', event => {
  event.notification.close()
  event.waitUntil((async () => {
    const pages = await clients.matchAll({type:'window', includeUncontrolled:true})
    const open = pages.find(page => new URL(page.url).pathname === '/')
    // A new page has no link of the dashboard and says so. An open one has it.
    if (!open) return clients.openWindow('/#today')
    open.postMessage('today')
    await open.focus()
  })())
})
