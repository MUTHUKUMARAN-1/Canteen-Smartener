// PREVIEW DATA ONLY. Invented numbers, used when CONFIG.USE_SAMPLE_DATA is true.
window.SAMPLE = (() => {
  const menu = [
    // id, name, meal, price, unit_cost, shelf_life_hours, typical demand
    ['idli','Idli (2 pcs)','Breakfast',20,9,4,120],
    ['dosa','Masala Dosa','Breakfast',40,18,2,70],
    ['biryani','Veg Biryani','Lunch',70,38,4,95],
    ['lemon-rice','Lemon Rice','Lunch',40,18,5,60],
    ['curd-rice','Curd Rice','Lunch',35,16,3,55],
    ['chapati','Chapati & Kurma','Lunch',45,21,4,65],
    ['samosa','Samosa','Snacks',15,7,6,140],
    ['filter-coffee','Filter Coffee','Snacks',15,6,1,160]
  ].map(([id,name,meal,price,unit_cost,shelf_life_hours,base]) =>
    ({ id, name, meal, price, unit_cost, shelf_life_hours, base, image: `images/${id}.svg` }));

  let seed = 7;
  const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const events = ['2026-11-20', '2026-12-04'];
  const records = [];
  for (let back = 27; back >= 0; back--) {
    const d = new Date(Date.UTC(2026, 11, 12 - back));
    if (d.getUTCDay() === 0) continue;                       // closed on Sundays
    const date = d.toISOString().slice(0, 10);
    const day_type = d.getUTCDay() === 6 ? 'saturday' : 'weekday';
    const event_flag = events.includes(date) ? 1 : 0;
    menu.forEach(m => {
      const factor = (day_type === 'saturday' ? .7 : 1) * (event_flag ? 1.25 : 1);
      const demand = Math.round(m.base * factor * (.82 + rand() * .36));
      const units_prepared = Math.round(m.base * factor * 1.05);
      const units_sold = Math.min(demand, units_prepared);
      records.push({ service_date: date, meal_slot: m.meal, item_id: m.id, units_prepared, units_sold,
        leftover_units: units_prepared - units_sold, other_disposal: 0, event_flag, day_type });
    });
  }
  // one deliberate mismatch so the reconciliation warning is visible
  records.find(r => r.service_date === '2026-12-12' && r.item_id === 'lemon-rice').leftover_units += 3;
  return { menu, records };
})();
