export const roomTypes = { flat: 'Flat', single: 'Single room', double: 'Double room', house: 'Full house' };

export function formatRent(amount) {
  return 'Rs. ' + Number(amount).toLocaleString('en-IN', { maximumFractionDigits: 2 });
}
