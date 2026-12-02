// Only a server acknowledgement advances the saved generation.
export class Autosaver {
  constructor({snapshot, send, apply, status, delay=650}) {
    Object.assign(this, {snapshot, send, apply, status, delay});
    this.generation = 0; this.saved = 0; this.inFlight = null;
    this.timer = null; this.blocked = false; this.error = null;
  }
  get dirty() { return this.generation > this.saved; }
  touch() {
    this.generation += 1; clearTimeout(this.timer);
    if (!this.blocked) {
      this.status('pending', 'Unsaved changes');
      this.timer = setTimeout(() => this.flush().catch(() => {}), this.delay);
    }
  }
  async flush() {
    clearTimeout(this.timer);
    if (this.blocked) throw this.error || new Error('Reload is required before saving.');
    if (this.inFlight) { await this.inFlight; return this.flush(); }
    if (!this.dirty) return;
    const generation = this.generation;
    const payload = this.snapshot();
    this.status('saving', 'Saving…');
    this.inFlight = this.send(payload).then(result => {
      this.apply(result); this.saved = generation; this.error = null;
      this.status(this.dirty ? 'pending' : 'saved', this.dirty ? 'Unsaved changes' : 'All changes saved');
    }).catch(error => {
      this.error = error;
      if ([401, 404, 409].includes(error.status)) this.blocked = true;
      this.status('error', error.message || 'Could not save. Your changes are still on this page.');
      throw error;
    }).finally(() => { this.inFlight = null; });
    await this.inFlight;
    if (this.dirty) return this.flush();
  }
}
