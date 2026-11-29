// Rugby Team Sheet Generator
// Global variables
let canvas, ctx;
let bgImage = new Image();
let logoImage = new Image();
let defaultLogoImage = new Image();
let bgLoaded = false, logoLoaded = false, defaultLogoLoaded = false;
let currentMode = 'team';
let currentFormat = 'post';
let deviceMode = 'desktop';
let layoutStyle = 'list';
let rugbyFormat = '15s';
let showResult = false;
let resultText = 'WIN';
let useDefaultLogo = false;
let styleOptions = {
    headerSize: 40,
    nameSize: 24,
    spacing: 52,
    circleRadius: 30,
    overlay: 70,
    shadow: 2,
    showGrid: false
};

// Constants
const POS7_NAMES = ['Prop', 'Hooker', 'Prop', 'Lock', 'Lock', 'Flanker', 'Flanker'];

// Utility functions
function hexToRgba(hex, alpha) {
    const r = parseInt(hex.slice(1, 3), 16);
    const g = parseInt(hex.slice(3, 5), 16);
    const b = parseInt(hex.slice(5, 7), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function getPlayers() {
    return JSON.parse(localStorage.getItem('rugbyPlayers') || '[]');
}

function getSubs() {
    return JSON.parse(localStorage.getItem('rugbySubs') || '[]');
}

function getPlayerCount() {
    return rugbyFormat === '7s' ? 7 : 15;
}

function getSubCount() {
    return rugbyFormat === '7s' ? 3 : 8;
}

function getSubStart() {
    return rugbyFormat === '7s' ? 8 : 16;
}

// Layout definitions
const layouts = buildLayouts();

function buildLayouts() {
    const layouts = { post: {}, story: {} };
    const postH = 1350, storyH = 1920;
    const formats = [
        { name: 'post', w: 1080, h: postH },
        { name: 'story', w: 1080, h: storyH }
    ];
    formats.forEach(f => {
        const L = layouts[f.name];
        const off = f.name === 'post' ? 350 : 600;
        L.teamList = {
            logo: { x: 540, y: off - 300, w: 200 },
            header: { x: 50, y: off - 50 },
            opponent: { x: 50, y: off + 20 },
            result: { x: 540, y: off + 100 },
            list: { x: 50, y: off + 120 },
            subsTitle: { x: 1030, y: off + 120 },
            subsList: { x: 1030, y: off + 170 }
        };
        L.teamList7 = {
            logo: { x: 540, y: off - 300, w: 200 },
            header: { x: 50, y: off - 50 },
            opponent: { x: 50, y: off + 20 },
            result: { x: 540, y: off + 100 },
            list: { x: 50, y: off + 120 },
            subsTitle: { x: 1030, y: off + 120 },
            subsList: { x: 1030, y: off + 170 }
        };
        L.teamPitch = {
            logo: { x: 540, y: off - 300, w: 200 },
            header: { x: 50, y: off - 50 },
            opponent: { x: 50, y: off + 20 },
            result: { x: 540, y: off + 100 },
            positions: [
                { x: 200, y: off + 150 }, { x: 540, y: off + 150 }, { x: 880, y: off + 150 },
                { x: 370, y: off + 250 }, { x: 710, y: off + 250 },
                { x: 200, y: off + 350 }, { x: 540, y: off + 350 }, { x: 880, y: off + 350 },
                { x: 100, y: off + 450 }, { x: 370, y: off + 450 }, { x: 710, y: off + 450 }, { x: 980, y: off + 450 },
                { x: 200, y: off + 550 }, { x: 540, y: off + 550 }, { x: 880, y: off + 550 },
                { x: 370, y: off + 650 }, { x: 710, y: off + 650 }
            ],
            subsTitle: { x: 540, y: off + 750 },
            subsList: { x: 540, y: off + 800 }
        };
        L.score = {
            logo: { x: 540, y: off - 300, w: 200 },
            opponent: { x: 540, y: off - 50 },
            result: { x: 540, y: off + 50 },
            scoreBig: { x: 540, y: off + 200 },
            scoreSub: { x: 540, y: off + 300 },
            details: { x: 540, y: off + 400 }
        };
    });
    return layouts;
}
