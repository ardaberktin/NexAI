'use strict';

const $ = (id) => document.getElementById(id);
const localConsole = location.origin === 'http://127.0.0.1:8768';

function notice(message = '') {
  $('notice').textContent = message;
  $('notice').hidden = !message;
}

function showLink(link, created = false) {
  $('create').hidden = true;
  $('owner').reset();
  $('link').value = link;
  $('created').hidden = !created;
  $('connect').hidden = false;
  $('connect-heading').focus();
}

async function requestSetup(options) {
  const response = await fetch(localConsole ? '/setup' : '/setup/status', {
    credentials: 'omit', redirect: 'error', ...options,
  });
  return { response, result: await response.json() };
}

async function loadSetup() {
  $('retry').hidden = true;
  notice('Checking your server…');
  try {
    const { response, result } = await requestSetup();
    if (!response.ok) throw new Error(result.error);
    if (result.owner_exists) {
      showLink(result.server_link);
    } else {
      if (result.storage === 'managed') {
        $('protection').textContent = 'Nex unlocks your archive automatically on this server, including after a restart. Protect the server and its local key.';
      } else if (result.storage === 'luks2') {
        $('protection').textContent = 'This server uses an encrypted volume. The host controls how it unlocks after a restart.';
      } else if (!localConsole) {
        throw new Error('Enable managed storage or mount the encrypted archive and audio volumes before setting up Nex.');
      }
      $('storage').hidden = !result.storage;
      $('create').hidden = false;
    }
    notice();
  } catch (error) {
    notice(error.message);
    $('retry').hidden = false;
  }
}

$('retry').addEventListener('click', loadSetup);
$('show').addEventListener('click', () => {
  const show = $('password').type === 'password';
  $('password').type = show ? 'text' : 'password';
  $('show').textContent = show ? 'Hide' : 'Show';
  $('show').setAttribute('aria-label', show ? 'Hide password' : 'Show password');
});

$('owner').addEventListener('submit', async (event) => {
  event.preventDefault();
  if ($('submit').disabled) return;
  $('submit').disabled = true;
  notice('Creating your account…');
  try {
    const { response, result } = await requestSetup({
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: $('username').value, password: $('password').value }),
    });
    if (response.status === 409) return await loadSetup();
    if (!response.ok) throw new Error(result.error);
    showLink(result.server_link, true);
    notice();
  } catch (error) {
    notice(error.message);
  } finally {
    $('submit').disabled = false;
  }
});

$('copy').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText($('link').value);
    notice('Server link copied.');
  } catch {
    $('link').select();
    notice('Copy the selected server link.');
  }
});

loadSetup();
