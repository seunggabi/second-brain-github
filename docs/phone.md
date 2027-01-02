# Notes from an iPhone with Shortcuts

Apple's Shortcuts app opens GitHub's page for a new note with the text filled in, and you press the button there. The iPhone holds no credential of this program: Safari is signed in to GitHub already. The next [`phone_import`](cli.md#notes-from-a-phone) on your computer saves the note.

**This was not tried on an iPhone.** The address and the import are tested on a computer with a stand-in for GitHub. The steps in Shortcuts are written from Apple's guide and may differ in detail.

To search notes on the phone without a network, see [the phone copy](cli.md#search-notes-on-a-phone-without-a-network).

## Before

```sh
.venv/bin/python src/cli.py phone_form --apply
.venv/bin/python src/cli.py phone_shortcut
```

The first command adds the issue form to your private data repository. The second prints the address for your repository and the steps. It writes nothing, and it refuses a repository that is not private. On the iPhone, sign in to github.com in Safari.

## Build the shortcuts

Make three shortcuts. They differ only in how they get the text.

| Shortcut | First actions |
| --- | --- |
| Share sheet (selected text or a page) | **Show in Share Sheet** on, input **Text**, **URLs**, **Safari web pages**; **Get URLs from Input**; **Text**: a first line `Source: shared`, then Shortcut Input, then the URLs on the next line |
| Typed | **Ask for Input** (Text) |
| Dictated | **Dictate Text** |

Then, in each of the three:

1. **URL Encode** the text.
2. **Text**: the address from `phone_shortcut`, with the encoded text instead of `TEXT`.
3. **Count** the characters of that text.
4. **If** more than 6000: **Show Alert** that the text is too long. **Otherwise**: **Open URL**.

Apple's [Shortcuts User Guide](https://support.apple.com/guide/shortcuts/welcome/ios) describes the share sheet in *Launch a shortcut from another app* and *Limit the input for a shortcut*, **Ask for Input** in *Use the Ask for Input action in a shortcut*, and **Open URL** in *Intro to URL schemes*. The input types **URLs** and **Safari web pages** and the names **Text**, **Dictate Text**, **Get URLs from Input**, **URL Encode**, **Count** and **Show Alert** were not checked there. The tests encode the text as this program does; how **URL Encode** treats `&`, `#`, `+` and `%` was not tried.

Keep `Source: shared` as the first line in the shortcut for the share sheet. A note with any line that starts with `Source:`, also one that you typed, is treated as text by others and can wait for your review; private fields and the part after `#` are removed from the addresses that start with `http://` or `https://`, as in the [web capture](cli.md#web-pages). Others, such as `www.…` or an app's own address, stay as they are. An address with something that looks like a token refuses the whole issue. Text that is written directly after an address, without a space, can be removed with its private part; the closed issue keeps the original.

## Save, cancel, send twice

- **GitHub's page is the preview.** It shows the title, the text and the other fields, and you can change them. Nothing is saved before you press the button that creates the issue.
- **Cancel:** close the page. Nothing was saved.
- **Sent twice:** two issues with the same text make one note. The second stays open with a comment.
- A text that reads like orders to an AI and was shared from elsewhere waits for [your review](cli.md#review-held-notes).
- The GitHub app may open the address instead of Safari. Whether it fills in the form was not tried.

## Length

The whole address may have at most 6,000 characters. Each Korean syllable takes 9 of them and an emoji 12, so about 600 Korean syllables fit. With a longer text the shortcut says so and opens nothing. Paste such a text into the form yourself.

GitHub documents that an address over its server limit shows `414 URI Too Long` ([Creating an issue from a URL query](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/creating-an-issue#creating-an-issue-from-a-url-query)) and names no number. 6,000 is a careful limit of this project, not one of GitHub.

## What stays, and taking access away

- **The text stands in the address.** It can stay in the history of the browser, also after you cancel, and in the history that the browser syncs to other devices. Delete it from the history if that matters, and do not send passwords or keys.
- The shared text reaches GitHub when the page opens, before you press the button, and private fields are removed only at the import. The closed issue keeps the original text.
- There is no pairing of this program that could expire. To take the access away, sign out of github.com on the iPhone, or end that session on another device under [Settings, Sessions](https://github.com/settings/sessions). Then delete the shortcuts.
