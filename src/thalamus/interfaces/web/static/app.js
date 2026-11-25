// The app's own script, beside htmx: the "Copy" buttons (as in Spine's app.js). A file, no inline
// script, no inline handler, no text of its own: what a button says comes from its data-
// attributes, in the page's language. The listener sits on the document, so it holds for parts
// htmx puts in anew.
(function () {
  "use strict";

  var COPIED_MS = 1500;     // how long a button says "Copied"

  // The text an element shows: a field's (textarea, input) as it is now, typed in included;
  // any other element's text.
  function shownText(element) {
    return "value" in element ? element.value : element.textContent;
  }

  // The fallback without the Clipboard API (http://127.0.0.1 is a secure context, but not every
  // browser says so): select the element's text and copy the selection. Once copied the
  // selection goes again; otherwise it stays, to copy by hand.
  function copyBySelection(element) {
    var field = "value" in element;
    var selection = window.getSelection();
    if (field) {
      element.select();
    } else {
      var range = document.createRange();
      range.selectNodeContents(element);
      selection.removeAllRanges();
      selection.addRange(range);
    }
    var done = false;
    try {
      done = document.execCommand("copy");
    } catch (error) {
      done = false;
    }
    if (done) {
      if (field) {
        element.setSelectionRange(element.value.length, element.value.length);
      } else {
        selection.removeAllRanges();
      }
    }
    return done;
  }

  // The button says its data-copied-label for a moment, then its data-copy-label again.
  function showCopied(button) {
    button.textContent = button.getAttribute("data-copied-label");
    button.setAttribute("data-copied", "");
    window.setTimeout(function () {
      button.textContent = button.getAttribute("data-copy-label");
      button.removeAttribute("data-copied");
    }, COPIED_MS);
  }

  // A button with data-copy="<id>" copies the text of the element with that id: a new token, a
  // snippet to connect a client.
  document.addEventListener("click", function (event) {
    var button = event.target instanceof Element ? event.target.closest("[data-copy]") : null;
    var element = button && document.getElementById(button.getAttribute("data-copy"));
    if (!element) {
      return;
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(shownText(element)).then(function () {
        showCopied(button);
      }, function () {
        if (copyBySelection(element)) {
          showCopied(button);
        }
      });
    } else if (copyBySelection(element)) {
      showCopied(button);
    }
  });
})();
