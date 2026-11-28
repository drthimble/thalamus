// The app's own script, beside htmx (as in Spine's app.js): the "Copy" buttons, no poll of the
// check's panel while text in it is selected, its "Copy" is in use or its "Output" is being
// pressed, its folded output kept as the user set it across the poll, and its state said to a
// screen reader when the poll changes it. A file, no inline script, no inline handler, no text of its own: what a button
// says comes from its data- attributes, in the page's language. The listeners sit on the
// document, so they hold for parts htmx puts in anew.
(function () {
  "use strict";

  var COPIED_MS = 1500;     // how long a button says "Copied"

  // Whether the user opened (true) or closed (false) the output of the check's panel (#check,
  // _check.html) on this page; null until they do, and the panel's own default holds (open once
  // the check ended with a warning or a failure).
  var checkOutOpen = null;

  // Whether a press on the panel's "Output" goes on: from pointerdown until pointerup,
  // pointercancel (a press the browser took over), contextmenu (a right-click or Ctrl+click,
  // whose menu can swallow the pointerup) or the click.
  var pressOnCheckOut = false;

  // Whether text inside the check's panel is selected: replacing the panel would drop it.
  function selectionInCheck() {
    var panel = document.getElementById("check");
    var selection = window.getSelection();
    return panel !== null && selection !== null && selection.rangeCount > 0 &&
      !selection.isCollapsed && selection.containsNode(panel, true);
  }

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

  // htmx sends no request whose htmx:beforeRequest is cancelled; the poll tries again a second
  // later. So the panel stays while text in it is selected, while the pointer is on its "Copy"
  // or a press on its "Output" goes on (a click whose press and release met two panels would be
  // lost) and while "Copy" says "Copied". Only the panel's own poll waits. For "Output" only the
  // press: the pointer rests on it after the click, and the output the user opened to watch must
  // go on.
  document.addEventListener("htmx:beforeRequest", function (event) {
    var panel = document.getElementById("check");
    if (panel === null || !panel.contains(event.detail.elt)) {
      return;
    }
    if (selectionInCheck() || document.querySelector("#check [data-copy]:hover") !== null ||
        pressOnCheckOut ||
        document.querySelector("#check [data-copied]") !== null) {
      event.preventDefault();
    }
  });

  document.addEventListener("pointerdown", function (event) {
    if (event.target instanceof Element &&
        event.target.closest("#check details.run-out > summary") !== null) {
      pressOnCheckOut = true;
    }
  });
  function pressEnded() {
    pressOnCheckOut = false;
  }
  document.addEventListener("pointerup", pressEnded);
  document.addEventListener("pointercancel", pressEnded);
  document.addEventListener("contextmenu", pressEnded);
  document.addEventListener("click", pressEnded);

  // The user opened or closed the output. "toggle" does not bubble, so the listener takes it in
  // the capture phase. Setting the state on a new panel (below) fires it too, with the state held
  // already.
  document.addEventListener("toggle", function (event) {
    if (event.target instanceof Element && event.target.matches("#check details.run-out")) {
      checkOutOpen = event.target.open;
    }
  }, true);

  // The panel htmx put in anew comes folded as the server renders it: give it the state the user
  // chose on this page. On htmx:afterSwap, before the browser paints (htmx:afterSettle comes 20 ms
  // later, and an opened output would stand closed until then, once a second).
  // The live region beside the panel (#check-live, there while the check runs) says the panel's
  // state to a screen reader: set only when it changed, so it is said once, not every second.
  document.addEventListener("htmx:afterSwap", function () {
    var details = document.querySelector("#check details.run-out");
    if (details !== null && checkOutOpen !== null) {
      details.open = checkOutOpen;
    }
    var live = document.getElementById("check-live");
    var state = document.querySelector("#check [data-state]");
    var said = state !== null ? state.textContent.trim() : "";
    if (live !== null && said !== "" && live.textContent !== said) {
      live.textContent = said;
    }
  });
})();
