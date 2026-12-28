const LEVEL_WORDS = { good: 'Good air', near: 'Near the limit', over: 'Over the limit', unknown: 'No reading' };
const REFRESH_INTERVAL = 10000;

const zones = JSON.parse(document.getElementById('zones').textContent);
const map = L.map('map', { scrollWheelZoom: false });
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
}).addTo(map);

// Lines of text as page elements, the first one in bold. Never as HTML: readings
// come from a public MQTT broker.
function lines(...texts) {
    const box = document.createElement('div');
    texts.forEach((text, i) => {
        const line = document.createElement(i ? 'div' : 'strong');
        line.textContent = text;
        box.append(line);
    });
    return box;
}

// The rectangle is the area in which the device considers itself inside the zone
const areas = zones.map(([lat, lon, half, name]) => ({
    name,
    shape: L.rectangle([[lat - half, lon - half], [lat + half, lon + half]], { weight: 2, fillOpacity: 0.45 })
        .addTo(map).bindTooltip('', { permanent: true, direction: 'center' }).bindPopup('')
}));
map.fitBounds(L.featureGroup(areas.map(area => area.shape)).getBounds(), { padding: [32, 32] });

function draw(readings) {
    const show = (value, unit) => value === null ? 'N/A' : value + unit;
    areas.forEach(({ name, shape }) => {
        const reading = readings.find(reading => reading.zone === name);
        const level = reading?.level ?? 'unknown';
        const color = getComputedStyle(document.querySelector(`.key .${level}`)).getPropertyValue('--bar').trim();
        shape.setStyle({ color, fillColor: color });
        const index = level === 'unknown' ? '' : Math.round(reading.aqm_index);
        // On a phone the zones are too close for two lines: the details are in the popup
        shape.setTooltipContent(map.getSize().x < 600 ? lines(`${name} ${index}`)
            : lines(name, level === 'unknown' ? LEVEL_WORDS.unknown : `${index}, ${LEVEL_WORDS[level].toLowerCase()}`));
        shape.setPopupContent(reading ? lines(
            name,
            `Air quality index: ${show(reading.aqm_index, '')}`,
            `CO₂: ${show(reading.sensors.AQM, ' ppm')}`,
            `Temperature: ${show(reading.sensors.Temperature, ' °C')}`,
            `Humidity: ${show(reading.sensors.Humidity, '%')}`,
            `Barrier: ${reading.status === null ? 'None' : reading.status ? 'Open' : 'Closed'}`,
            `Last reading: ${reading.time} UTC`
        ) : lines(name, 'No reading yet'));
    });
}

async function refreshMap() {
    const response = await fetch('/RealTime/download');
    if (response.ok) draw(await response.json());
}

draw([]);
refreshMap().catch(error => console.error('Refresh failed:', error));
setInterval(() => {
    if (!document.hidden) refreshMap().catch(error => console.error('Refresh failed:', error));
}, REFRESH_INTERVAL);
