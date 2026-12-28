const CONFIRMATION_ATTEMPTS = 10;  // one per second
const NOTIFICATION_URL = '/notify';  // mock endpoint of the public entity

const failures = {};  // barrier -> {action, message} of a command that failed

// Kept when the page updates, until the barrier gets there or a new command
function showFailures() {
    for (const card of document.querySelectorAll('.barrier')) {
        const failure = failures[card.dataset.id];
        if (!failure || card.dataset.state === { open: 'open', close: 'closed' }[failure.action]) continue;
        card.querySelector('.error').textContent = failure.message;
        card.querySelector('.error').hidden = false;
    }
}

async function callServer(url, body) {
    const response = await fetch(url, body && {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
    });
    if (response.status === 401) location.href = '/login';
    return response.json();
}

async function moveBarrier(barrierId, action) {
    const card = [...document.querySelectorAll('.barrier')].find(card => card.dataset.id === barrierId);
    const previous = { state: card.dataset.state, status: card.querySelector('.status').textContent };
    const buttons = [...document.querySelectorAll('[data-barrier]')]
        .filter(button => button.dataset.barrier === barrierId)
        .map(button => ({ button, disabled: button.disabled }));

    delete failures[barrierId];
    card.dataset.state = 'moving';
    card.querySelector('.status').textContent = `${action === 'open' ? 'Opening' : 'Closing'}, waiting for confirmation…`;
    card.querySelector('.error').hidden = true;
    buttons.forEach(({ button }) => { button.disabled = true; });

    let error;
    try {
        const sent = await callServer('/control_barrier', { barrier_id: barrierId, action });
        error = sent.status === 'success' ? await confirmation(sent.request_id) : sent.message;
    } catch (failure) {
        console.error('Barrier command failed:', failure);
        error = 'The server did not answer. Check the barrier before trying again.';
    }

    card.dataset.state = previous.state;
    card.querySelector('.status').textContent = previous.status;
    buttons.forEach(({ button, disabled }) => { button.disabled = disabled; });
    if (error) {
        failures[barrierId] = { action, message: error };
        showFailures();
    } else {
        await refreshLive();
    }
}

// Returns an error message, or nothing once the barrier has confirmed
async function confirmation(requestId) {
    for (let attempt = 0; attempt < CONFIRMATION_ATTEMPTS; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        const answer = await callServer(`/check_barrier_status?request_id=${requestId}`);
        if (answer.status === 'completed') return;
        if (answer.status === 'refused') return 'Refused: the emergency button of the barrier was just pressed. Check that the rescuers have passed, then try again in a minute.';
    }
    return 'The barrier did not confirm. It may be offline.';
}

// Tells the public entities about each unsafe reading, once
async function notifyUnsafeZones() {
    const data = document.getElementById('unsafe');
    if (!data) return;
    for (const zone of JSON.parse(data.textContent)) {
        const key = `notified ${zone.zone}`;
        if (sessionStorage.getItem(key) === zone.time) continue;
        await callServer(NOTIFICATION_URL, {
            message: `Air Quality Index exceeds threshold: ${zone.aqm_index}`,
            zone: zone.zone
        });
        sessionStorage.setItem(key, zone.time);
    }
    const notified = document.getElementById('notified');
    if (notified) notified.hidden = false;
}

const notify = () => notifyUnsafeZones().catch(error => console.error('Notification failed:', error));

document.addEventListener('click', event => {
    const button = event.target.closest('[data-barrier]');
    if (button) moveBarrier(button.dataset.barrier, button.dataset.action);
});
document.addEventListener('live-updated', notify);
document.addEventListener('live-updated', showFailures);
notify();
