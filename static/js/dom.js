/* 白星 · 最小的共享件
   ★ 拆文件是为了"找得到"，不是为了造框架 —— 所以这一层只有两个谁都要的小函数，
     不引任何依赖，也没有状态。 */

/** 按 id 取元素。全项目都这么取，比 querySelector 快一点，也不会误伤。 */
export const $ = (id) => document.getElementById(id);

/** 把数字夹进 0…1。氛围条那类"比例"计算全用它。 */
export const clamp01 = (x) => Math.max(0, Math.min(1, x));
