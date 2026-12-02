<?php
namespace OPNsense\NetDiscover;

class IndexController extends \OPNsense\Base\IndexController
{
    public function indexAction()
    {
        $this->view->generalForm = $this->getForm("general");
        $this->view->pick('OPNsense/NetDiscover/index');
    }

    public function mapAction()
    {
        $this->view->pick('OPNsense/NetDiscover/map');
    }
}
