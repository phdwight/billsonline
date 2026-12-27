/* Bills Online PWA lifecycle: SW registration, update banner, install prompt, offline UX. */
(function () {
  'use strict';

  const offlineBanner = document.getElementById('pwa-offline-banner');
  const reconnectBanner = document.getElementById('pwa-reconnect-banner');
  const reconnectDismiss = document.getElementById('pwa-reconnect-dismiss');
  const updateBanner = document.getElementById('pwa-update-banner');
  const updateBtn = document.getElementById('pwa-update-btn');
  const updateDismiss = document.getElementById('pwa-update-dismiss');
  const installBtn = document.getElementById('pwa-install-btn');

  let waitingWorker = null;
  let updateRequested = false;
  let reloading = false;
  let deferredPrompt = null;
  let sawOffline = navigator.onLine === false;

  function isStandalone() {
    return (
      window.matchMedia('(display-mode: standalone)').matches ||
      window.matchMedia('(display-mode: minimal-ui)').matches ||
      window.navigator.standalone === true
    );
  }

  function showUpdateBanner(worker) {
    if (!updateBanner || !worker) return;
    waitingWorker = worker;
    if (updateBtn) {
      updateBtn.disabled = false;
    }
    updateBanner.hidden = false;
  }

  function hideUpdateBanner() {
    waitingWorker = null;
    if (updateBtn) {
      updateBtn.disabled = false;
    }
    if (updateBanner) {
      updateBanner.hidden = true;
    }
  }

  function hideInstallButton() {
    if (installBtn) {
      installBtn.hidden = true;
      installBtn.disabled = false;
    }
  }

  function hasPostForm() {
    return Array.from(document.querySelectorAll('form')).some(
      (form) => (form.getAttribute('method') || 'get').toLowerCase() === 'post'
    );
  }

  function syncOnlineState(event) {
    const offline = navigator.onLine === false;
    if (offlineBanner) {
      offlineBanner.hidden = !offline;
    }
    document.body.classList.toggle('is-offline', offline);

    if (offline) {
      sawOffline = true;
      if (reconnectBanner) {
        reconnectBanner.hidden = true;
      }
    } else if (event && event.type === 'online' && sawOffline && hasPostForm() && reconnectBanner) {
      reconnectBanner.hidden = false;
    }

    const controls = document.querySelectorAll(
      'button[type="submit"], button:not([type]), input[type="submit"], input[type="file"]'
    );
    for (const control of controls) {
      const form = control.form || control.closest('form');
      if (!form) continue;
      const method = (form.getAttribute('method') || 'get').toLowerCase();
      if (method !== 'post') continue;

      const label = control.type === 'file' ? control.closest('label') : null;
      if (offline) {
        if (!control.disabled) {
          control.disabled = true;
          control.dataset.pwaOfflineDisabled = '1';
          if (label) {
            label.classList.add('is-offline-disabled');
            label.setAttribute('aria-disabled', 'true');
          }
        }
      } else if (control.dataset.pwaOfflineDisabled === '1') {
        control.disabled = false;
        delete control.dataset.pwaOfflineDisabled;
        if (label) {
          label.classList.remove('is-offline-disabled');
          label.removeAttribute('aria-disabled');
        }
      }
    }
  }

  syncOnlineState();
  window.addEventListener('online', syncOnlineState);
  window.addEventListener('offline', syncOnlineState);

  for (const el of document.querySelectorAll('[data-pwa-reload]')) {
    el.addEventListener('click', () => {
      window.location.reload();
    });
  }

  if (reconnectDismiss) {
    reconnectDismiss.addEventListener('click', () => {
      if (reconnectBanner) {
        reconnectBanner.hidden = true;
      }
    });
  }

  window.addEventListener('beforeinstallprompt', (event) => {
    if (isStandalone() || !installBtn) return;
    event.preventDefault();
    deferredPrompt = event;
    installBtn.hidden = false;
  });

  if (installBtn) {
    installBtn.addEventListener('click', async () => {
      if (!deferredPrompt) return;
      installBtn.disabled = true;
      try {
        await deferredPrompt.prompt();
        await deferredPrompt.userChoice;
      } catch (_err) {
        // Ignore dismissed or interrupted install prompts.
      } finally {
        deferredPrompt = null;
        hideInstallButton();
      }
    });
  }

  window.addEventListener('appinstalled', () => {
    deferredPrompt = null;
    hideInstallButton();
  });

  if (updateBtn) {
    updateBtn.addEventListener('click', () => {
      if (!waitingWorker) return;
      if (waitingWorker.state === 'activated' || waitingWorker.state === 'redundant') {
        if (!reloading) {
          reloading = true;
          window.location.reload();
        }
        return;
      }
      updateRequested = true;
      updateBtn.disabled = true;
      waitingWorker.postMessage({ type: 'SKIP_WAITING' });
    });
  }

  if (updateDismiss) {
    updateDismiss.addEventListener('click', () => {
      if (updateBanner) {
        updateBanner.hidden = true;
      }
    });
  }

  function watchInstallingWorker(registration, worker) {
    if (!worker) return;
    worker.addEventListener('statechange', () => {
      if (worker.state === 'installed' && navigator.serviceWorker.controller) {
        showUpdateBanner(registration.waiting || worker);
      }
    });
  }

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (updateRequested && !reloading) {
        reloading = true;
        window.location.reload();
      } else {
        hideUpdateBanner();
      }
    });

    navigator.serviceWorker
      .register('/sw.js', { scope: '/' })
      .then((registration) => {
        if (registration.waiting && navigator.serviceWorker.controller) {
          showUpdateBanner(registration.waiting);
        }
        if (registration.installing) {
          watchInstallingWorker(registration, registration.installing);
        }
        registration.addEventListener('updatefound', () => {
          watchInstallingWorker(registration, registration.installing);
        });
      })
      .catch(() => {
        // Service worker registration failed (e.g. non-secure context or blocked).
      });
  }
})();
