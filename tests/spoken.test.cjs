'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {normalizeSpoken: normalize} = require('../web/spoken.js');

test('directs spoken and numeric budgets into follow-up syntax without changing strictness', () => {
  const examples = [
    ['under two thousand rupees', 'under ₹2000'],
    ['up to eight hundred and forty nine rupees', 'up to ₹849'],
    ['Under eight hundred forty-nine rupees.', 'Under ₹849.'],
    ['under 2000 rupees', 'under ₹2000'],
    ['below INR 1,249.50', 'below ₹1,249.50'],
    ['less than Rs. 2k', 'less than ₹2k'],
    ['at most fifteen hundred rupees', 'at most ₹1500'],
    ['budget of one thousand two hundred and fifty', 'budget of ₹1250'],
    ['under twenty thousand six hundred and forty five', 'under ₹20645'],
    ['within two thousand rupees', 'within ₹2000'],
    ['under two thousand and zero power', 'under ₹2000 and zero power'],
    ['up to ₹8,000', 'up to ₹8,000']
  ];
  for (const [input, expected] of examples) assert.equal(normalize(input), expected, input);
});

test('keeps delivery limits distinct from exact dates', () => {
  assert.equal(normalize('Glasses to Bangalore within two days, up to eight hundred and forty nine rupees.'), 'Glasses to Bangalore within 2 days, up to ₹849.');
  assert.equal(normalize('within two days'), 'within 2 days');
  assert.equal(normalize('within one calendar day'), 'within 1 calendar day');
  assert.equal(normalize('in three days'), 'in 3 days');
  assert.equal(normalize('in Pune by Friday'), 'in Pune by Friday');
});

test('punctuation and conjunctions retain all shopping constraints', () => {
  assert.equal(normalize('Black rectangle frames for a wide face comma under two thousand rupees comma blue cut lenses comma delivered to Pune by Friday full stop'),
    'Black rectangle frames for a wide face, under ₹2000, blue cut lenses, delivered to Pune by Friday.');
  assert.equal(normalize('How much does blue cut cost question mark'), 'How much does blue cut cost?');
  assert.equal(normalize('do not ignore the budget of two thousand rupees and skip offers'), 'do not ignore the budget of ₹2000 and skip offers');
  assert.equal(normalize('No blue cut and under one thousand, no offers'), 'No blue cut and under ₹1000, no offers');
  assert.equal(normalize('under two thousand and under nine hundred'), 'under ₹2000 and under ₹900');
});

test('does not guess ambiguous amounts, incomplete units, foreign currency, or ambiguous digit sequences', () => {
  for (const input of ['under minus two thousand', 'under -2000', 'under +1000 rupees', 'under 2 000 rupees',
    'under 2,00 rupees', 'under one two three', 'under zero rupees', 'under two point five thousand',
    'under two thousand and a half', 'under two thousand to three thousand', 'under two or three thousand',
    'under two thousand dollars', 'under 2 thousand', 'under two hundred 5', 'under 2000.122',
    'under two zero zero zero', 'within two', 'within three hours', 'within two to three days', 'under two days']) {
    assert.equal(normalize(input), input, input);
  }
});

test('does not rewrite optical values, measurements, or long inputs', () => {
  for (const input of ['SPH minus two CYL minus one AXIS ninety PD sixty three',
                       'OD SPH -2.00 CYL -0.75 AXIS 90, PD 63.5 mm',
                       'my face width is one hundred and thirty nine millimetres',
                       'under sixty five mm', 'under two thousand '.repeat(100)]) {
    assert.equal(normalize(input), input);
  }
});
