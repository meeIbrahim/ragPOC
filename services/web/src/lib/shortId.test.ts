import { expect, test } from "vitest";
import { shortId } from "./shortId";

test("shortId keeps 8 chars of a hash and passes short values through", () => {
  expect(shortId("8aee0f4038f0dc61b8393ac261d3becd")).toBe("8aee0f40");
  expect(shortId("v1")).toBe("v1");
  expect(shortId("")).toBe("");
});
