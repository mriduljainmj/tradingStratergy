/**
 * Focus ("expand") a chart frame. Uses the real Fullscreen API where it exists
 * (desktop, Android) and locks to landscape when the browser allows it. iPhone
 * Safari has no element fullscreen, so there the frame is pinned over the whole
 * viewport with CSS (`.ax-focus`) and the user simply turns the phone sideways.
 */
const PSEUDO = 'ax-focus';

export function focusedElement(): Element | null {
  return document.fullscreenElement || document.querySelector('.' + PSEUDO);
}

function lockLandscape() {
  try {
    const lock = (screen.orientation as any)?.lock;
    if (typeof lock === 'function')
      (screen.orientation as any).lock('landscape').catch(() => undefined);
  } catch {
    /* unsupported — user can rotate manually */
  }
}

function unlock() {
  try {
    screen.orientation?.unlock?.();
  } catch {
    /* ignore */
  }
}

export async function enterFocus(el: HTMLElement) {
  if (typeof el.requestFullscreen === 'function') {
    try {
      await el.requestFullscreen();
      lockLandscape();
      return;
    } catch {
      /* fall through to the CSS overlay */
    }
  }
  el.classList.add(PSEUDO);
  document.body.classList.add('ax-focus-lock');
  lockLandscape();
  document.dispatchEvent(new Event('fullscreenchange'));
}

export async function exitFocus() {
  if (document.fullscreenElement) await document.exitFullscreen();
  document.querySelector('.' + PSEUDO)?.classList.remove(PSEUDO);
  document.body.classList.remove('ax-focus-lock');
  unlock();
  document.dispatchEvent(new Event('fullscreenchange'));
}

export async function toggleFocus(el: HTMLElement) {
  if (focusedElement() === el) await exitFocus();
  else {
    if (focusedElement()) await exitFocus();
    await enterFocus(el);
  }
}
