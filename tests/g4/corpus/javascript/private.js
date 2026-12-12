// Private class members, the brand check, and optional member access
class Counter {
  #count = 0;
  #step;
  static #instances = 0;
  #enum = "reserved";
  #class;
  #if = 1;
  #\u0061bc = 2;

  constructor(step) {
    this.#step = step;
    Counter.#instances = Counter.#instances + 1;
  }

  #next() { return this.#count + this.#step; }
  *#values() { yield this.#count; }
  async #load() { return await this.#next(); }
  static #make(step) { return new Counter(step); }

  get #half() { return this.#count / 2 / 1; }
  set #half(value) { this.#count = value * 2; }
  static get #total() { return Counter.#instances; }

  increment() {
    this.#count = this.#next();
    return this.#half;
  }

  static isCounter(value) {
    return #count in value && !(#step in value === false);
  }

  static peek(value) {
    return value?.#count;
  }

  reserved() {
    return this.#enum + this.#class + this.#if + this.#abc;
  }
}

const options = { size: { width: 4 } };
const width = options?.size?.width;
const first = options.list?.[0];
console.log(Counter.isCounter(new Counter(1)), width, first);
