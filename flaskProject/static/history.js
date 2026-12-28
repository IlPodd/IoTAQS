// One small chart per zone, all with the same axes so that they can be compared
const SVG = 'http://www.w3.org/2000/svg';
const HEIGHT = 220, LEFT = 44, RIGHT = 12, TOP = 14, BOTTOM = 28;
const HOUR = 3600000;
const STEP = { day: HOUR / 6, week: HOUR, month: 24 * HOUR, all: 24 * HOUR };
const STEP_NAME = { day: '10 minutes', week: 'hour', month: 'day', all: 'day' };

const container = document.getElementById('charts');
if (container) {
    const { zones, period } = JSON.parse(document.getElementById('chart-data').textContent);
    const series = Object.entries(zones).map(([name, points]) => ({
        name,
        points: points.map(([time, index]) => ({ time: Date.parse(time.replace(' ', 'T') + 'Z'), index }))
    }));
    const times = series.flatMap(({ points }) => points.map(point => point.time));
    // A single instant would leave the axis without a width
    const start = Math.min(...times) - STEP[period], end = Math.max(...times) + STEP[period];
    const highest = Math.max(120, ...series.flatMap(({ points }) => points.map(point => point.index)));
    const tick = [50, 100, 200, 500, 1000, 2000, 5000].find(size => highest / size <= 4) ?? 10 ** Math.ceil(Math.log10(highest / 4));
    const top = Math.ceil(highest / tick) * tick;

    const format = (time, options) => new Date(time).toLocaleString('en-GB', { timeZone: 'UTC', ...options });
    const axisTime = time => period === 'day'
        ? format(time, { hour: '2-digit', minute: '2-digit' })
        : format(time, { day: 'numeric', month: 'short' });
    const fullTime = time => format(time, { day: 'numeric', month: 'short', year: 'numeric',
        ...(STEP[period] < 24 * HOUR && { hour: '2-digit', minute: '2-digit' }) });

    const add = (parent, name, attributes, text) => {
        const node = document.createElementNS(SVG, name);
        Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
        if (text !== undefined) node.textContent = text;
        parent.append(node);
        return node;
    };

    const draw = ({ svg, tip, points }, id) => {
        const width = svg.clientWidth;
        const x = time => LEFT + (time - start) / (end - start) * (width - LEFT - RIGHT);
        const y = index => HEIGHT - BOTTOM - index / top * (HEIGHT - TOP - BOTTOM);
        svg.replaceChildren();
        tip.hidden = true;

        for (let value = 0; value <= top; value += tick) {
            add(svg, 'line', { class: 'grid', x1: LEFT, x2: width - RIGHT, y1: y(value), y2: y(value) });
            add(svg, 'text', { x: LEFT - 8, y: y(value) + 4, 'text-anchor': 'end' }, value.toLocaleString('en'));
        }
        const labels = [...new Set([start, (start + end) / 2, end].map(axisTime))];
        labels.forEach((label, i) => {
            const at = labels.length > 1 ? i / (labels.length - 1) : 0.5;
            add(svg, 'text', { x: LEFT + at * (width - LEFT - RIGHT), y: HEIGHT - 6,
                'text-anchor': at === 0 ? 'start' : at === 1 ? 'end' : 'middle' }, label);
        });
        add(svg, 'line', { class: 'limit', x1: LEFT, x2: width - RIGHT, y1: y(100), y2: y(100) });

        // Join readings only if they are close in time: the station moves between
        // zones, and a line across a gap would show air that nobody measured
        const joined = i => i > 0 && i < points.length && points[i].time - points[i - 1].time <= 3 * STEP[period];
        const path = points.map((point, i) => `${joined(i) ? 'L' : 'M'}${x(point.time)} ${y(point.index)}`).join('');
        add(svg, 'path', { class: 'line', d: path });
        // The same line again in the warning color, visible only above the limit
        const clip = `above-${id}`;
        add(add(svg, 'clipPath', { id: clip }), 'rect', { x: 0, y: 0, width, height: y(100) });
        add(svg, 'path', { class: 'line over', d: path, 'clip-path': `url(#${clip})` });
        // Dots on the last reading and on those that no line reaches
        points.forEach(({ time, index }, i) => {
            if (i < points.length - 1 && (joined(i) || joined(i + 1))) return;
            add(svg, 'circle', { class: index > 100 ? 'dot over' : 'dot', cx: x(time), cy: y(index), r: 5 });
        });
        add(svg, 'text', { class: 'limit-name', x: LEFT + 6, y: y(100) - 7 }, 'Limit 100');
        const cursor = add(svg, 'line', { class: 'cursor', y1: TOP, y2: HEIGHT - BOTTOM, visibility: 'hidden' });

        let current = points.length;
        const select = i => {
            current = Math.max(0, Math.min(points.length - 1, i));
            const { time, index } = points[current];
            const strong = document.createElement('strong'), span = document.createElement('span');
            strong.textContent = `${Math.round(index)}${index > 100 ? ', over the limit' : ''}`;
            span.textContent = fullTime(time);
            tip.replaceChildren(strong, span);
            tip.hidden = false;
            const left = x(time) + 10;
            tip.style.left = `${left + tip.offsetWidth > width ? Math.max(0, x(time) - 10 - tip.offsetWidth) : left}px`;
            cursor.setAttribute('x1', x(time));
            cursor.setAttribute('x2', x(time));
            cursor.setAttribute('visibility', 'visible');
        };
        const clear = () => { tip.hidden = true; cursor.setAttribute('visibility', 'hidden'); };
        svg.onpointermove = event => {
            const at = event.clientX - svg.getBoundingClientRect().left;
            const distance = point => Math.abs(x(point.time) - at);
            select(points.reduce((best, point, i) => distance(point) < distance(points[best]) ? i : best, 0));
        };
        svg.onpointerleave = clear;
        svg.onblur = clear;
        svg.onfocus = () => select(points.length - 1);
        svg.onkeydown = event => {
            const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
            if (!move) return;
            event.preventDefault();
            select(current + move);
        };
    };

    const charts = series.map(({ name, points }) => {
        const box = document.createElement('section');
        box.className = 'chart over';  // .over gives the color of what is above the limit
        const title = document.createElement('h2');
        title.textContent = name === 'out' ? 'Outside every zone' : name;
        const caption = document.createElement('p');
        caption.className = 'note';
        caption.style.margin = 0;
        caption.textContent = `Air quality index, average per ${STEP_NAME[period]}`;
        const svg = document.createElementNS(SVG, 'svg');
        svg.setAttribute('tabindex', 0);
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', `${title.textContent}: air quality index from ${fullTime(points[0].time)} to ${fullTime(points.at(-1).time)}, highest ${Math.round(Math.max(...points.map(point => point.index)))}. Use the arrow keys to read each value.`);
        const tip = document.createElement('div');
        tip.className = 'tip';
        tip.setAttribute('role', 'status');
        tip.hidden = true;
        box.append(title, caption, svg, tip);
        container.append(box);
        return { svg, tip, points };
    });
    charts.forEach((chart, id) => draw(chart, id));
    let shownWidth = container.clientWidth;
    new ResizeObserver(() => {
        if (container.clientWidth === shownWidth) return;
        shownWidth = container.clientWidth;
        charts.forEach((chart, id) => draw(chart, id));
    }).observe(container);
}
