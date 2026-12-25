## About

This is an addon for [qToggleServer](https://github.com/qtoggle/qtoggleserver).

It pushes events to an MQTT broker.


## Install

Install the `qtoggleserver-mqtt` package as shown in
[Add-ons](https://github.com/qtoggle/qtoggleserver/wiki/Add-ons#installation), then restart qToggleServer.


## Usage

In qToggleServer, open _Event Handlers_, choose _Add Event Handler_ and pick _MQTT Publisher_ as the driver. The form
describes each field. See [Event Handlers](https://github.com/qtoggle/qtoggleserver/wiki/Event-Handlers) for more
about filters.


## Messages

Without a template, a message holds the event as JSON, with all the fields that templates may use. _JSON Fields_ keeps
only some of them.

To send something else, write a template for all messages, or one for each type of event, as shown in
[Template Notifications](https://github.com/qtoggle/qtoggleserver/wiki/Template-Notifications). Here, a template is
always a text, without a title and a body.

The topic is a template too, so each device, port or type of event can have a topic of its own. For example, this one
gives each port a topic:

    {{device_attrs.name}}/{{port.get_id()}}

The username, the password and the client ID may also be templates. They can only use `device_attrs` and `metadata`.
