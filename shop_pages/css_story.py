"""Editorial styles: 3D atelier, lookbook reel, brand story, newsletter, footer."""

CSS_STORY = r"""
/* 3D Atelier */

.atelier {
  overflow: hidden;
  background: radial-gradient(90% 70% at 50% 8%, #2c2620 0%, var(--ink-deep) 58%, #100e0b 100%);
  color: var(--cream);
}

.atelier .eyebrow {
  color: var(--gold);
}

.atelier .section-head {
  margin-left: auto;
  margin-right: auto;
  text-align: center;
}

.atelier .section-head p:not(.eyebrow) {
  margin: 0 auto;
  color: rgba(245, 238, 226, 0.7);
}

.atelier .muted {
  color: rgba(245, 238, 226, 0.62);
}

.ring-stage {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  height: clamp(390px, 44vw, 520px);
  max-width: 1100px;
  margin: 8px auto 6px;
  perspective: 1150px;
  cursor: grab;
  touch-action: pan-y;
  user-select: none;
  -webkit-user-select: none;
}

.ring-stage:active {
  cursor: grabbing;
}

.ring {
  position: relative;
  width: 230px;
  height: 328px;
  transform: rotateY(0deg);
  transform-style: preserve-3d;
  will-change: transform;
}

.ring-card {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 10px 10px 14px;
  border: 1px solid rgba(251, 247, 239, 0.16);
  border-radius: 18px;
  background: rgba(251, 247, 239, 0.06);
  color: var(--cream);
  text-align: center;
  box-shadow: 0 30px 60px rgba(0, 0, 0, 0.35);
  transition: background 0.25s ease, border-color 0.25s ease;
}

.ring-card:hover,
.ring-card:focus-visible {
  background: rgba(251, 247, 239, 0.14);
  border-color: rgba(236, 211, 163, 0.6);
}

.ring-card img {
  flex: none;
  width: 100%;
  height: 228px;
  object-fit: cover;
  border-radius: 12px;
  pointer-events: none;
}

.ring-name {
  font-family: var(--serif);
  font-size: 1.08rem;
  line-height: 1.1;
}

.ring-price {
  color: #ecd3a3;
  font-size: 0.68rem;
  letter-spacing: 0.16em;
}

.ring.is-dragging .ring-card {
  transition: none;
}

.ring-controls {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 18px;
  margin-top: 6px;
}

.atelier .icon-button {
  border-color: rgba(251, 247, 239, 0.28);
  color: var(--cream);
}

.atelier .icon-button:hover {
  border-color: rgba(251, 247, 239, 0.6);
  background: rgba(251, 247, 239, 0.12);
}

.ring-arrow {
  width: 46px;
  height: 46px;
  font-size: 1.05rem;
}

.ring-hint {
  color: rgba(245, 238, 226, 0.6);
  font-size: 0.68rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.ring-hint kbd {
  padding: 2px 6px;
  border: 1px solid rgba(251, 247, 239, 0.28);
  border-radius: 5px;
  font: inherit;
}

.ring-foot {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  margin-top: 20px;
  text-align: center;
}

.ring-foot .muted {
  max-width: 54ch;
  font-size: 0.8rem;
}

.ring-toggle {
  padding: 11px 20px;
  border: 1px solid rgba(251, 247, 239, 0.4);
  border-radius: 999px;
  background: transparent;
  color: var(--cream);
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  transition: background 0.2s ease, color 0.2s ease, border-color 0.2s ease;
}

.ring-toggle:hover {
  background: rgba(251, 247, 239, 0.12);
}

.ring-toggle[aria-pressed="true"] {
  background: #ecd3a3;
  border-color: #ecd3a3;
  color: var(--ink);
}

/* Lookbook */

.lookbook {
  display: grid;
  grid-template-columns: 1.02fr 1fr;
  grid-template-rows: auto 1fr;
  gap: clamp(22px, 4vw, 56px);
  align-items: start;
  background: var(--cream);
}

.lookbook-copy {
  grid-column: 1;
  grid-row: 1;
  align-self: end;
}

.lookbook-copy h2 {
  margin-bottom: 18px;
  font-size: clamp(2.3rem, 4.8vw, 4rem);
}

.lookbook-copy p:not(.eyebrow) {
  max-width: 44ch;
  color: var(--ink-soft);
}

.lookbook-media {
  position: relative;
  grid-column: 2;
  grid-row: 1 / span 2;
  justify-self: end;
  width: min(100%, 430px);
}

.lookbook-video {
  width: 100%;
  aspect-ratio: 4 / 5;
  object-fit: cover;
  border-radius: var(--radius);
  background: var(--sand);
  box-shadow: var(--shadow);
}

.lookbook-tag {
  position: absolute;
  left: 16px;
  bottom: 16px;
  margin: 0;
  padding: 8px 14px;
  border-radius: 999px;
  background: rgba(20, 17, 13, 0.6);
  color: var(--paper);
  font-size: 0.62rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  backdrop-filter: blur(6px);
}

.lookbook-shots {
  grid-column: 1;
  grid-row: 2;
  display: flex;
  flex-direction: column;
  align-self: start;
  width: 100%;
  margin-top: 6px;
}

.shot-button {
  display: flex;
  align-items: baseline;
  gap: 14px;
  width: 100%;
  padding: 11px 0;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: none;
  color: var(--ink);
  font-family: var(--serif);
  font-size: clamp(1.25rem, 2vw, 1.7rem);
  text-align: left;
  transition: color 0.2s ease, padding-left 0.2s ease;
}

.shot-button:hover {
  padding-left: 10px;
  color: var(--terracotta-dark);
}

.shot-no {
  color: var(--terracotta);
  font-family: var(--sans);
  font-size: 0.64rem;
  font-weight: 600;
  letter-spacing: 0.2em;
}

/* Story */

.story {
  display: grid;
  grid-template-columns: 1.1fr 0.9fr;
  gap: clamp(28px, 5vw, 72px);
  align-items: center;
  background: var(--sand);
}

.story h2 {
  margin-bottom: 18px;
  font-size: clamp(2.3rem, 4.8vw, 4rem);
}

.story-copy p:not(.eyebrow) {
  max-width: 54ch;
  color: var(--ink-soft);
}

.values {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 26px;
}

.values li {
  position: relative;
  padding-left: 22px;
  font-size: 0.95rem;
}

.values li::before {
  content: "";
  position: absolute;
  left: 0;
  top: 0.62em;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--terracotta);
}

.stats {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1px;
  margin: 0;
  overflow: hidden;
  border: 1px solid rgba(30, 27, 22, 0.14);
  border-radius: var(--radius);
  background: rgba(30, 27, 22, 0.14);
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: clamp(20px, 2.6vw, 32px);
  background: var(--paper);
}

.stat dt {
  order: 2;
  color: var(--ink-soft);
  font-size: 0.66rem;
  font-weight: 600;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

.stat dd {
  order: 1;
  margin: 0;
  font-family: var(--serif);
  font-size: clamp(2.4rem, 4vw, 3.4rem);
  line-height: 1;
}

/* Newsletter */

.newsletter {
  background: var(--terracotta);
  color: var(--paper);
  text-align: center;
}

.newsletter .eyebrow {
  color: #f3d9a4;
}

.newsletter h2 {
  margin-bottom: 14px;
  font-size: clamp(2.3rem, 4.8vw, 3.8rem);
}

.newsletter > p:not(.eyebrow):not(.form-note) {
  max-width: 46ch;
  margin: 0 auto;
  color: rgba(251, 247, 239, 0.88);
}

.signup {
  max-width: 560px;
  margin: 28px auto 0;
  text-align: left;
}

.signup label {
  color: rgba(251, 247, 239, 0.9);
}

.signup-row {
  display: flex;
  gap: 10px;
}

.signup input {
  flex: 1;
  min-width: 0;
  border: 1px solid rgba(251, 247, 239, 0.45);
  background: rgba(20, 17, 13, 0.18);
  color: var(--paper);
}

.signup input::placeholder {
  color: rgba(251, 247, 239, 0.6);
}

.signup input:focus-visible {
  border-color: var(--paper);
  outline-color: var(--paper);
}

.newsletter .button-primary {
  flex: none;
  background: var(--paper);
  color: var(--ink);
}

.newsletter .button-primary:hover {
  background: var(--ink);
  color: var(--paper);
}

.form-note {
  min-height: 1.4em;
  margin: 14px 0 0;
  color: #fbe9c4;
  font-size: 0.86rem;
  text-align: center;
}

/* Footer */

.site-footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 24px;
  padding: clamp(34px, 5vw, 56px) var(--gutter);
  background: var(--ink-deep);
  color: rgba(245, 238, 226, 0.72);
  font-size: 0.84rem;
}

.site-footer .footer-brand {
  margin-bottom: 8px;
  color: var(--cream);
  font-family: var(--serif);
  font-size: 1.9rem;
  letter-spacing: 0.2em;
}

/* Responsive */

@media (max-width: 980px) {
  .lookbook {
    grid-template-columns: 1fr;
    grid-template-rows: auto;
  }

  .lookbook-copy {
    grid-column: 1;
    grid-row: auto;
  }

  .lookbook-media {
    grid-column: 1;
    grid-row: auto;
    justify-self: start;
    width: min(100%, 380px);
    margin-top: 8px;
  }

  .lookbook-shots {
    grid-column: 1;
    grid-row: auto;
    margin-top: 14px;
  }

  .story {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .signup-row {
    flex-direction: column;
  }

  .signup .button {
    width: 100%;
  }

  .ring-hint {
    display: none;
  }

  .ring-stage {
    height: 400px;
    perspective: 900px;
  }
}

@media (prefers-reduced-motion: reduce) {
  html {
    scroll-behavior: auto;
  }

  *,
  *::before,
  *::after {
    animation-duration: 0.001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
  }

  .marquee-track {
    animation: none;
    transform: none;
  }

  .js .reveal {
    opacity: 1;
    transform: none;
    transition: none;
  }

  dialog.drawer[open],
  dialog.product-dialog[open] {
    animation: none;
  }
}
"""
