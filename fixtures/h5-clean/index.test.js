'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { add } = require('./index.js');

test('add(1,2) === 3', () => {
  assert.strictEqual(add(1, 2), 3);
});

test('add(-1,1) === 0', () => {
  assert.strictEqual(add(-1, 1), 0);
});
