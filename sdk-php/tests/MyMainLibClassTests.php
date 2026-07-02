<?php

namespace Umar\FeedpleSdk\Tests;

use PHPUnit\Framework\TestCase;
use Umar\FeedpleSdk\MyMainLibClass;

class MyMainLibClassTest extends TestCase
{
    public function testToUpperCase()
    {
        $this->assertEquals('HELLO', MyMainLibClass::toUpperCase('hello'));
    }
}