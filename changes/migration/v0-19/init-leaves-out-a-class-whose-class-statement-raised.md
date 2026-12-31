---
table: domain-model
order: 550
---
**`init()` leaves out a class whose class statement raised**

`init()` registers only the classes whose class statement finished, so the first error of a class statement is no longer hidden by a second one from `init()`.

---fix---

None.
Code that forced a garbage collection or kept the class outside the domain folder to avoid the second error can drop that step.
